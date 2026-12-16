"""HTTP client for gen.pollinations.ai, kept free of bpy so it can be tested
outside Blender."""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field

API_BASE = "https://gen.pollinations.ai"

# Image models listed by GET /models on 2026-12-17. The first one is the
# default: it is free of paid-only restrictions and fast enough for previews.
MODELS: list[tuple[str, str]] = [
    ("tongyi-mai/z-image-turbo", "Z-Image Turbo (fast)"),
    ("black-forest-labs/flux.1-schnell", "FLUX.1 Schnell (fast)"),
    ("black-forest-labs/flux.1.1-pro", "FLUX 1.1 Pro"),
    ("black-forest-labs/flux.2-flex", "FLUX.2 Flex"),
    ("black-forest-labs/flux.1-kontext-pro", "FLUX.1 Kontext Pro"),
    ("openmoss/moss-image", "MOSS Image"),
    ("microsoft/mai-image-2.7", "MAI Image 2.7"),
    ("microsoft/mai-image-2.7-flash", "MAI Image 2.7 Flash"),
    ("microsoft/mai-image-2.6", "MAI Image 2.6"),
    ("black-forest-labs/flux.2-klein-4b", "FLUX.2 Klein 4B"),
    ("community/tomdacatto/nano-banana-pro", "Nano Banana Pro (community)"),
]
DEFAULT_MODEL = MODELS[0][0]

CONTENT_TYPE_EXT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/avif": ".avif",
}


class PollinationsError(RuntimeError):
    """An error with a message that is safe to show in the UI."""


@dataclass
class ImageJob:
    """One image request running on a worker thread.

    The worker only touches plain Python state. Blender data is created by the
    caller once the job is done, on the main thread.
    """

    prompt: str
    api_key: str
    model: str = DEFAULT_MODEL
    width: int = 1024
    height: int = 1024
    seed: int = 0
    enhance: bool = False
    timeout: int = 180
    output_dir: str = ""
    status: str = "queued"
    error: str | None = None
    filepath: str | None = None
    content_type: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    _thread: threading.Thread | None = field(default=None, repr=False)

    def start(self) -> "ImageJob":
        self._thread = threading.Thread(
            target=self._run, name="pollinations-image", daemon=True
        )
        self._thread.start()
        return self

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def done(self) -> bool:
        return self.status in {"done", "error", "cancelled"}

    def _run(self) -> None:
        try:
            self.status = "requesting"
            data, content_type = self._fetch()
            if self._cancel.is_set():
                self.status = "cancelled"
                return
            self.status = "saving"
            ext = CONTENT_TYPE_EXT.get(content_type.split(";")[0].strip(), ".jpg")
            directory = self.output_dir or os.path.join(
                os.path.expanduser("~"), ".cache", "pollinations-blender"
            )
            os.makedirs(directory, exist_ok=True)
            name = "polli-%s-%s%s" % (
                time.strftime("%Y%m%d-%H%M%S"),
                uuid.uuid4().hex[:6],
                ext,
            )
            path = os.path.join(directory, name)
            with open(path, "wb") as handle:
                handle.write(data)
            self.filepath = path
            self.content_type = content_type
            self.status = "done"
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            if self._cancel.is_set():
                self.status = "cancelled"
            else:
                self.error = str(exc)
                self.status = "error"
        finally:
            self.finished_at = time.time()

    def _fetch(self) -> tuple[bytes, str]:
        if not self.api_key:
            raise PollinationsError(
                "No API key. Open Preferences > Add-ons > Pollinations Image "
                "Studio and paste a key from https://enter.pollinations.ai/keys"
            )
        if not self.prompt.strip():
            raise PollinationsError("Prompt is empty")

        query = {
            "model": self.model,
            "width": str(self.width),
            "height": str(self.height),
            "nologo": "true",
        }
        if self.seed:
            query["seed"] = str(self.seed)
        if self.enhance:
            query["enhance"] = "true"

        url = "%s/image/%s?%s" % (
            API_BASE,
            urllib.parse.quote(self.prompt.strip(), safe=""),
            urllib.parse.urlencode(query),
        )
        request = urllib.request.Request(
            url,
            headers={
                "Authorization": "Bearer %s" % self.api_key,
                "Accept": "image/*",
                "User-Agent": "PollinationsImageStudio/0.1 (Blender)",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                content_type = response.headers.get("Content-Type", "")
                body = response.read()
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                payload = exc.read().decode("utf-8", "replace")
                parsed = json.loads(payload)
                detail = parsed.get("error") or parsed.get("message") or payload
            except Exception:  # noqa: BLE001 - best effort only
                detail = exc.reason or ""
            raise PollinationsError(
                "HTTP %s from Pollinations: %s" % (exc.code, str(detail)[:300])
            ) from exc
        except urllib.error.URLError as exc:
            raise PollinationsError("Network error: %s" % (exc.reason,)) from exc
        except TimeoutError as exc:
            raise PollinationsError(
                "Request timed out after %s seconds" % self.timeout
            ) from exc

        if not content_type.startswith("image/"):
            preview = body[:300].decode("utf-8", "replace")
            raise PollinationsError(
                "Expected an image, got %s: %s" % (content_type or "no content type", preview)
            )
        if not body:
            raise PollinationsError("Pollinations returned an empty image")
        return body, content_type


def fetch_models(api_key: str, timeout: int = 30) -> list[dict]:
    """Return the raw model list from GET /models (used by the CLI tool)."""
    request = urllib.request.Request(
        API_BASE + "/models",
        headers={
            "Authorization": "Bearer %s" % api_key,
            "Accept": "application/json",
            "User-Agent": "PollinationsImageStudio/0.1 (Blender)",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.load(response)
    if isinstance(payload, list):
        return payload
    for key in ("data", "models"):
        if isinstance(payload.get(key), list):
            return payload[key]
    return []

"""Pollinations sign-in for desktop apps: the OAuth device flow.

The add-on never asks for a password. It requests a short user code, opens
enter.pollinations.ai in the browser, and polls until the user approves. The
result is a scoped ``sk_...`` key that spends from that user's own balance, with
a budget and expiry they choose on the consent screen.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

ENTER_BASE = "https://enter.pollinations.ai"
DEVICE_CODE_URL = ENTER_BASE + "/api/device/code"
DEVICE_TOKEN_URL = ENTER_BASE + "/api/device/token"
USERINFO_URL = ENTER_BASE + "/api/device/userinfo"

# Publishable App Key of this add-on. It is not a secret: it only labels the
# consent screen with the add-on name. Sign-in works without it.
APP_KEY = "pk_nwIYyRuzvy0creza"


class AuthError(RuntimeError):
    pass


@dataclass
class DeviceLogin:
    """State of one sign-in attempt, updated by a worker thread."""

    client_id: str = APP_KEY
    scope: str = "profile usage"
    budget: str = "10"
    expiry: str = "30"
    status: str = "idle"  # idle|pending|authorized|error|cancelled|expired
    user_code: str = ""
    verification_uri: str = ""
    verification_uri_complete: str = ""
    interval: int = 5
    error: str = ""
    access_token: str = ""
    username: str = ""
    name: str = ""
    expires_at: float = 0.0
    _device_code: str = field(default="", repr=False)
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    _thread: threading.Thread | None = field(default=None, repr=False)

    def request_code(self) -> "DeviceLogin":
        """Ask for a user code.

        This performs network I/O, so it runs on the worker thread started by
        ``start()``. Never call it from Blender's main thread: a slow network
        would freeze the interface for the whole request timeout.
        """
        self.status = "pending"
        payload = {"client_id": self.client_id, "scope": self.scope}
        if self.budget:
            payload["budget"] = self.budget
        if self.expiry:
            payload["expiry"] = self.expiry
        code_status, data = self._post_json(DEVICE_CODE_URL, payload)
        if code_status != 200 or "device_code" not in data:
            self.status = "error"
            self.error = data.get("error") or "Could not start sign-in"
            raise AuthError(self.error)
        self._device_code = data["device_code"]
        self.user_code = data.get("user_code", "")
        self.verification_uri = data.get("verification_uri", ENTER_BASE + "/device")
        self.verification_uri_complete = data.get(
            "verification_uri_complete",
            "%s?user_code=%s"
            % (self.verification_uri, urllib.parse.quote(self.user_code)),
        )
        self.interval = int(data.get("interval") or 5)
        self.expires_at = time.time() + int(data.get("expires_in") or 1800)
        return self

    def start(self) -> "DeviceLogin":
        """Request a user code and poll for the key, all off the main thread."""
        self.status = "pending"
        self._thread = threading.Thread(
            target=self._run, name="pollinations-signin", daemon=True
        )
        self._thread.start()
        return self

    def cancel(self) -> None:
        self._cancel.set()
        if self.status == "pending":
            self.status = "cancelled"

    @property
    def done(self) -> bool:
        return self.status in {"authorized", "error", "cancelled", "expired"}

    def _post_json(self, url: str, payload: dict, timeout: int = 30) -> tuple[int, dict]:
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "PollinationsImageStudio/0.1 (Blender)",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            try:
                return exc.code, json.loads(raw)
            except ValueError:
                return exc.code, {"error": raw.strip()[:300]}
        except urllib.error.URLError as exc:
            raise AuthError("Network error: %s" % (exc.reason,)) from exc

    def _run(self) -> None:
        try:
            if not self._device_code:
                self.request_code()

            while not self._cancel.is_set():
                if time.time() > self.expires_at:
                    self.status = "expired"
                    self.error = "The sign-in code expired. Try again."
                    return
                time.sleep(self.interval)
                if self._cancel.is_set():
                    self.status = "cancelled"
                    return
                status, token = self._post_json(
                    DEVICE_TOKEN_URL, {"device_code": self._device_code}
                )
                if status == 200 and token.get("access_token"):
                    self.access_token = token["access_token"]
                    self._fetch_profile()
                    self.status = "authorized"
                    return
                error = (token.get("error") or "").lower()
                if error in {"authorization_pending", "pending"}:
                    continue
                if error == "slow_down":
                    self.interval += 5
                    continue
                if error in {"expired_token", "expired"}:
                    self.status = "expired"
                    self.error = "The sign-in code expired. Try again."
                    return
                if error in {"access_denied", "denied"}:
                    self.status = "error"
                    self.error = "Sign-in was declined"
                    return
                self.status = "error"
                self.error = token.get("error_description") or error or "Sign-in failed"
                return
            self.status = "cancelled"
        except AuthError as exc:
            self.status = "error"
            self.error = str(exc)
        except Exception as exc:  # noqa: BLE001 - shown in the panel
            self.status = "error"
            self.error = str(exc)

    def _fetch_profile(self) -> None:
        request = urllib.request.Request(
            USERINFO_URL,
            headers={
                "Authorization": "Bearer %s" % self.access_token,
                "Accept": "application/json",
                "User-Agent": "PollinationsImageStudio/0.1 (Blender)",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                data = json.loads(response.read().decode("utf-8"))
            self.username = data.get("preferred_username") or ""
            self.name = data.get("name") or ""
        except Exception:  # noqa: BLE001 - optional cosmetics only
            pass

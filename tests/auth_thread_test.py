"""Check that sign-in never blocks Blender's main thread.

``DeviceLogin.start()`` must return at once: the device-code request and the
polling loop both run on the worker thread. A slow network may only show up as
a late ``user_code``, never as a frozen interface.

    python3 tests/auth_thread_test.py
"""

from __future__ import annotations

import importlib.util
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
AUTH_PATH = os.path.join(os.path.dirname(HERE), "auth.py")

spec = importlib.util.spec_from_file_location("polli_auth", AUTH_PATH)
auth = importlib.util.module_from_spec(spec)
sys.modules["polli_auth"] = auth  # dataclasses look the module up by name
spec.loader.exec_module(auth)

CALLS: list[tuple[str, str]] = []


def fake_post(self, url, payload, timeout=30):
    CALLS.append((url, threading.current_thread().name))
    if url == auth.DEVICE_CODE_URL:
        time.sleep(0.4)  # a slow network must not reach the caller
        return 200, {
            "device_code": "dev-123",
            "user_code": "ABCD-EFGH",
            "verification_uri": auth.ENTER_BASE + "/device",
            "interval": 1,
            "expires_in": 60,
        }
    return 400, {"error": "authorization_pending"}


def main() -> int:
    auth.DeviceLogin._post_json = fake_post

    login = auth.DeviceLogin()
    started = time.monotonic()
    login.start()
    elapsed = time.monotonic() - started

    assert elapsed < 0.1, "start() blocked the caller for %.2fs" % elapsed
    assert login.status == "pending", "status should be pending, got %r" % login.status

    deadline = time.monotonic() + 5
    while not login.user_code and time.monotonic() < deadline:
        time.sleep(0.05)

    assert login.user_code == "ABCD-EFGH", "user code never arrived"
    assert CALLS, "no request was made"
    assert all(name == "pollinations-signin" for _, name in CALLS), CALLS
    assert all(threading.main_thread().name != name for _, name in CALLS)

    login.cancel()
    print("PASS: start() returned in %.3fs, code %s came from %s"
          % (elapsed, login.user_code, CALLS[0][1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())

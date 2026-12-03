"""Send push notifications through ntfy (https://ntfy.sh).

The topic name is a secret: anyone who knows it can subscribe AND post. It is read
from the NTFY_TOPIC environment variable (a GitHub Actions secret) and never logged
or committed.
"""

from __future__ import annotations

import os

import requests

NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh")


class NotifyError(Exception):
    pass


def send(message: str, *, title: str = "Market Down Detector", dry_run: bool = False) -> None:
    """Post one notification. In dry-run mode just print it instead of sending."""
    if dry_run:
        print(f"[dry-run] would send: {title!r}: {message}")
        return

    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        raise NotifyError("NTFY_TOPIC is not set — cannot send notification")

    # HTTP header values must be latin-1; keep the title safe so an em-dash or other
    # special character can never crash the send. The message body is UTF-8 and unaffected.
    safe_title = title.encode("latin-1", "replace").decode("latin-1")

    url = f"{NTFY_SERVER.rstrip('/')}/{topic}"
    try:
        resp = requests.post(
            url,
            data=message.encode("utf-8"),
            headers={"Title": safe_title},
            timeout=20,
        )
        resp.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        raise NotifyError(f"ntfy send failed: {exc}") from exc

"""Local-disk storage for feedback ticket attachments.

Bytes live under settings.FEEDBACK_UPLOAD_DIR/<storageKey>; storageKey is
"<feedbackId>/<attachmentId><ext>", generated server-side (never from the client
filename), so a key can't escape the upload dir. Swap this module for an object
store (e.g. DigitalOcean Spaces) without touching the routes."""
import os
from pathlib import Path
from typing import Optional

from fastapi import UploadFile

from app.config import settings

# Explicit allow-list, never "image/*": SVG (image/svg+xml) carries script, and the web
# app opens attachments as same-origin blob URLs.
ALLOWED_IMAGE = {"image/png", "image/jpeg", "image/gif", "image/webp"}
ALLOWED_VIDEO = {"video/mp4", "video/quicktime", "video/webm"}
_CHUNK = 1024 * 1024


class UploadTooLarge(Exception):
    pass


def attachment_kind(mime_type: Optional[str]) -> Optional[str]:
    """image | video for allowed types, else None."""
    if not mime_type:
        return None
    if mime_type in ALLOWED_IMAGE:
        return "image"
    if mime_type in ALLOWED_VIDEO:
        return "video"
    return None


def _root() -> Path:
    return Path(settings.FEEDBACK_UPLOAD_DIR).resolve()


def path_for(storage_key: str) -> Path:
    p = (_root() / storage_key).resolve()
    if _root() not in p.parents:
        raise ValueError("storage key escapes upload dir")
    return p


async def save_upload(file: UploadFile, storage_key: str) -> int:
    """Stream the upload to disk; returns its size. Raises UploadTooLarge (and removes
    the partial file) past FEEDBACK_UPLOAD_MAX_MB."""
    limit = settings.FEEDBACK_UPLOAD_MAX_MB * 1024 * 1024
    dest = path_for(storage_key)
    dest.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    try:
        with open(dest, "wb") as out:
            while chunk := await file.read(_CHUNK):
                size += len(chunk)
                if size > limit:
                    raise UploadTooLarge()
                out.write(chunk)
    except BaseException:
        if dest.exists():
            os.remove(dest)
        raise
    return size

"""Private file storage for attachments and generated reports.

Files live outside the web root (LGOS_UPLOAD_DIR, a Docker volume) under random keys and are only ever
served through an authorised API endpoint. Type is checked by content (magic bytes), not by the name.
"""

from __future__ import annotations

import hashlib
import secrets
from pathlib import Path

from fastapi import HTTPException

from app.config import get_settings

MAGIC = {
    b"%PDF-": "application/pdf",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"PK\x03\x04": "application/zip",  # docx/xlsx are zip containers
}
ALLOWED_UPLOADS = {"application/pdf", "image/png", "image/jpeg"}


def sniff(data: bytes) -> str | None:
    for sig, ctype in MAGIC.items():
        if data.startswith(sig):
            return ctype
    if data[:12].startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def root() -> Path:
    p = Path(get_settings().upload_dir)
    p.mkdir(parents=True, exist_ok=True)
    return p


def safe_name(name: str) -> str:
    keep = "".join(ch for ch in name if ch.isalnum() or ch in "._- ()" or "؀" <= ch <= "ۿ")
    return (keep.strip() or "file")[:120]


def check_upload(data: bytes, allowed: set[str] = ALLOWED_UPLOADS) -> str:
    limit = get_settings().max_upload_mb * 1024 * 1024
    if len(data) == 0:
        raise HTTPException(422, "Empty file.")
    if len(data) > limit:
        raise HTTPException(413, f"File larger than {get_settings().max_upload_mb} MB.")
    ctype = sniff(data)
    if ctype not in allowed:
        raise HTTPException(415, "Unsupported file type. Allowed: PDF, PNG, JPEG.")
    return ctype


def store(data: bytes, folder: str) -> tuple[str, str]:
    """Write bytes; returns (storage_key, sha256)."""
    digest = hashlib.sha256(data).hexdigest()
    key = f"{folder}/{secrets.token_hex(16)}"
    path = root() / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return key, digest


def load(key: str) -> bytes:
    path = (root() / key).resolve()
    if root().resolve() not in path.parents:
        raise HTTPException(400, "Invalid storage key.")
    if not path.exists():
        raise HTTPException(410, "File is no longer available.")
    return path.read_bytes()

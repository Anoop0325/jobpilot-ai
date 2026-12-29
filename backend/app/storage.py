"""Private file storage. Files live in one folder per candidate under random names."""
import shutil
import uuid
from pathlib import Path

from .config import settings


def path(key: str) -> Path:
    root = settings.storage_dir.resolve()
    resolved = (root / key).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("Invalid storage key")
    return resolved


def save(candidate_id: int, extension: str, data: bytes) -> str:
    key = f"{candidate_id}/{uuid.uuid4().hex}{extension}"
    target = path(key)
    settings.storage_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    target.parent.mkdir(exist_ok=True, mode=0o700)
    target.touch(mode=0o600)
    target.write_bytes(data)
    return key


def delete(key: str) -> None:
    path(key).unlink(missing_ok=True)


def delete_candidate(candidate_id: int) -> None:
    folder = path(str(candidate_id))
    if folder.exists():
        shutil.rmtree(folder)

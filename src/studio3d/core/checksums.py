"""SHA-256 streaming checksum calculation and verification helpers."""

from __future__ import annotations

import hashlib
from pathlib import Path

from studio3d.core.exceptions import ChecksumMismatchError

CHUNK_SIZE = 1024 * 1024  # 1 MiB


def compute_sha256(file_path: Path) -> str:
    """Compute hex SHA-256 digest for a file without loading it all into memory."""
    if not file_path.is_file():
        raise FileNotFoundError(f"Cannot hash missing file: {file_path}")
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while chunk := handle.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def verify_sha256(file_path: Path, expected_sha256: str) -> None:
    """Raise ChecksumMismatchError if file is missing or its digest does not match."""
    if not file_path.is_file():
        raise ChecksumMismatchError(f"Missing file during integrity check: {file_path}")
    actual = compute_sha256(file_path)
    if actual.lower() != expected_sha256.lower():
        raise ChecksumMismatchError(
            f"SHA-256 mismatch for {file_path}: expected {expected_sha256}, got {actual}"
        )

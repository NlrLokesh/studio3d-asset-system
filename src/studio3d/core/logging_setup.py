"""Structured logging setup with rotating file handler and console output."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional


def configure_logging(
    log_dir: Path,
    level: str = "INFO",
    logger_name: str = "studio3d",
    console: bool = True,
) -> logging.Logger:
    """Configure and return the application logger with rotating file output."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "studio3d.log"

    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logger = logging.getLogger(logger_name)
    logger.setLevel(numeric_level)
    logger.propagate = False

    # Replace existing handlers to avoid duplicate lines across reloads/tests.
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
    )

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(numeric_level)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    if console:
        stream_handler = logging.StreamHandler()
        stream_handler.setLevel(numeric_level)
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)

    return logger


def get_logger(name: Optional[str] = None) -> logging.Logger:
    """Return a child logger under the studio3d namespace."""
    base = "studio3d"
    if not name or name == base:
        return logging.getLogger(base)
    if name.startswith(f"{base}."):
        return logging.getLogger(name)
    return logging.getLogger(f"{base}.{name}")

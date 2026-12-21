from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def mask_secret(value: str, *, head: int = 4, tail: int = 4) -> str:
    text = str(value or "").strip()
    if len(text) <= head + tail:
        return "***"
    return f"{text[:head]}***{text[-tail:]}"


def setup_logger(
    name: str,
    *,
    log_dir: str | Path | None = None,
    level: str | None = None,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 5,
) -> logging.Logger:
    """Configure a console + rotating UTF-8 file logger."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    resolved_level_name = (level or os.getenv("LOG_LEVEL", "INFO")).upper()
    resolved_level = getattr(logging, resolved_level_name, logging.INFO)
    logger.setLevel(resolved_level)
    logger.propagate = False

    formatter = logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT)

    console = logging.StreamHandler()
    console.setLevel(resolved_level)
    console.setFormatter(formatter)
    logger.addHandler(console)

    folder = Path(log_dir or os.getenv("LOG_DIR", "./logs"))
    folder.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        folder / f"{name}.log",
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
    )
    file_handler.setLevel(resolved_level)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger

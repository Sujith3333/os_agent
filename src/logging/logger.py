"""
Application logging configuration.

Provides centralized setup for standard library logging across the OS agent,
including daily log rotation and a 7-day retention period.
"""

from __future__ import annotations

import logging
from logging.handlers import TimedRotatingFileHandler
import os
from pathlib import Path
import sys

from dotenv import load_dotenv

# Ensure environment variables are loaded
load_dotenv()

DEFAULT_LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
DEFAULT_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
DEFAULT_LOG_DIR = os.getenv("LOG_DIR", "logs")
DEFAULT_RETENTION_DAYS = int(os.getenv("LOG_RETENTION_DAYS", "7"))
DEFAULT_LOG_TO_CONSOLE = os.getenv("LOG_TO_CONSOLE", "false").lower() in ("true", "1", "yes")


def setup_logging(
    level: str | None = None,
    log_format: str | None = None,
    log_dir: str | Path | None = None,
    retention_days: int | None = None,
    log_to_console: bool | None = None,
) -> None:
    """
    Configures standard library logging for the application:
      1. Daily rotating file handler (logs/app.log) with 7-day retention.
      2. Optional console stdout stream (disabled by default to keep chat clean).
    """
    target_level = level or DEFAULT_LOG_LEVEL
    target_format = log_format or DEFAULT_LOG_FORMAT
    target_dir = Path(log_dir or DEFAULT_LOG_DIR)
    target_retention = retention_days if retention_days is not None else DEFAULT_RETENTION_DAYS
    enable_console = log_to_console if log_to_console is not None else DEFAULT_LOG_TO_CONSOLE

    # Ensure log directory exists
    target_dir.mkdir(parents=True, exist_ok=True)
    log_file_path = target_dir / "app.log"

    formatter = logging.Formatter(target_format)

    # 1. Daily Timed Rotating File Handler (rotates daily, keeps last N days)
    file_handler = TimedRotatingFileHandler(
        filename=log_file_path,
        when="D",
        interval=1,
        backupCount=target_retention,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    # Configure root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(target_level)
    root_logger.handlers.clear()
    root_logger.addHandler(file_handler)

    # 2. Optional Console Stream Handler
    if enable_console:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formatter)
        root_logger.addHandler(console_handler)


def get_logger(name: str) -> logging.Logger:
    """
    Returns a configured Logger instance for the given module name.
    """
    return logging.getLogger(name)

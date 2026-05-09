"""
Structured logging configuration.

Provides a consistent log format across all modules,
with separate handlers for console (dev) and file (prod).

Log levels:
    - Development: DEBUG (console only)
    - Production:  INFO console + WARNING file (with rotation)
"""

import logging
import logging.handlers
import os
import sys
from pathlib import Path


def setup_logging(app_name: str = "women_safety") -> logging.Logger:
    """
    Configure and return the application logger.

    Args:
        app_name: The root logger name.

    Returns:
        Configured logger instance.
    """
    logger = logging.getLogger(app_name)
    log_level = os.getenv("LOG_LEVEL", "DEBUG" if os.getenv("FLASK_DEBUG") else "INFO")
    logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))

    # Prevent duplicate handlers on re-init
    if logger.handlers:
        return logger

    # --- Formatter (structured, grep-friendly) ---
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s:%(funcName)s:%(lineno)d | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # --- Console handler (always active) ---
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    console_handler.setLevel(logging.DEBUG)
    logger.addHandler(console_handler)

    # --- File handler (production: rotating file, max 10MB x 5 backups) ---
    if os.getenv("FLASK_ENV") == "production":
        log_dir = Path(os.getenv("LOG_DIR", "logs"))
        log_dir.mkdir(exist_ok=True)

        file_handler = logging.handlers.RotatingFileHandler(
            filename=log_dir / f"{app_name}.log",
            maxBytes=10 * 1024 * 1024,  # 10 MB
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        file_handler.setLevel(logging.WARNING)
        logger.addHandler(file_handler)

        # Separate error log for critical issues
        error_handler = logging.handlers.RotatingFileHandler(
            filename=log_dir / f"{app_name}_error.log",
            maxBytes=10 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        error_handler.setFormatter(formatter)
        error_handler.setLevel(logging.ERROR)
        logger.addHandler(error_handler)

    return logger

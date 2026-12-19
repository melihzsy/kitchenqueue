"""Structured JSON logging.

Every log line is a single JSON object on stdout. Docker captures stdout,
Grafana Alloy reads it from the Docker engine and ships it to Loki, where the
"level" field becomes a label we can filter on.
"""

import json
import logging
import os
import sys
from datetime import datetime, timezone


class JsonFormatter(logging.Formatter):
    def __init__(self, static_fields: dict):
        super().__init__()
        self.static_fields = static_fields

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **self.static_fields,
        }
        # Extra key/value pairs passed as log.info("...", extra={"fields": {...}})
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def setup_logging() -> logging.Logger:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        JsonFormatter(
            {
                "service": "kitchenqueue",
                "student_id": os.getenv("STUDENT_ID", "20222022377"),
                "student_name": os.getenv("STUDENT_NAME", "Melih Özsoy"),
            }
        )
    )
    level = os.getenv("LOG_LEVEL", "INFO").upper()

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)

    # Make uvicorn's own messages JSON as well instead of plain text.
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers = [handler]
        logger.propagate = False

    # Our middleware already writes one access log per request (with the
    # duration), so uvicorn's own access log would only duplicate it.
    logging.getLogger("uvicorn.access").disabled = True

    return logging.getLogger("kitchenqueue")

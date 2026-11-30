import json
import logging
from datetime import datetime, timezone


class JSONFormatter(logging.Formatter):
    """로그 한 건을 JSON 한 줄로 만든다"""

    def format(self, record):
        log_data = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        if record.exc_info:
            log_data["exception"] = self.formatException(record.exc_info)

        return json.dumps(log_data, ensure_ascii=False)


def setup_logging():
    """앱 로그를 JSON으로 내보낸다"""
    handler = logging.StreamHandler()
    handler.setFormatter(JSONFormatter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)

    # SQL 로그는 경고 이상만
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

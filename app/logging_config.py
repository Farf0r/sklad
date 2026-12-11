import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


class RequestIdFilter(logging.Filter):
    def filter(self, record):
        record.request_id = request_id_var.get()
        return True


class JsonLogFormatter(logging.Formatter):
    def format(self, record):
        data = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "event": getattr(record, "event", "application"),
            "request_id": getattr(record, "request_id", "-"),
        }
        # Шаблоны сообщений приложения статичны. Аргументы и текст исключений могут
        # содержать параметры SQL или данные запроса, поэтому их не форматируем.
        if record.name.startswith("app."):
            data["message"] = record.msg
        for field in ("method", "path", "status", "result", "duration_ms", "error_type"):
            if hasattr(record, field):
                data[field] = getattr(record, field)
        return json.dumps(data, ensure_ascii=False)


def setup_logging(level: str, log_file: str | None = None):
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))

    formatter = JsonLogFormatter()
    for handler in handlers:
        handler.setFormatter(formatter)
        handler.addFilter(RequestIdFilter())

    root = logging.getLogger()
    root.handlers = handlers
    root.setLevel(level.upper())

    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    # Каждый запрос пишет RequestLogMiddleware с шаблоном маршрута.
    logging.getLogger("uvicorn.access").disabled = True

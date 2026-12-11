import logging
import re
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware

from app.errors import error_response
from app.logging_config import request_id_var
from app.metrics import observe_request

logger = logging.getLogger("app.requests")
REQUEST_ID = re.compile(r"[A-Za-z0-9-]{1,36}")
HTTP_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"}


class RequestLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        request_id = request.headers.get("X-Request-ID", "")
        if not REQUEST_ID.fullmatch(request_id):
            request_id = uuid.uuid4().hex[:12]
        request.state.request_id = request_id
        token = request_id_var.set(request_id)
        start = time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception as error:
                logger.error(
                    "необработанная ошибка",
                    extra={"event": "request_exception", "error_type": type(error).__name__},
                )
                response = error_response(request, 500, "Внутренняя ошибка сервера")

            elapsed = time.perf_counter() - start
            status = response.status_code
            path = getattr(request.scope.get("route"), "path", "unmatched")
            method = request.method if request.method in HTTP_METHODS else "OTHER"
            if path != "/metrics" and not request.url.path.startswith("/static"):
                observe_request(method, path, status, elapsed)
                level, result = logging.INFO, "ok"
                if status >= 500:
                    level, result = logging.ERROR, "server_error"
                elif status >= 400:
                    level, result = logging.WARNING, "client_error"
                logger.log(
                    level,
                    "HTTP-запрос завершён",
                    extra={
                        "event": "http_request",
                        "method": method,
                        "path": path,
                        "status": status,
                        "result": result,
                        "duration_ms": round(elapsed * 1000, 3),
                    },
                )
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            request_id_var.reset(token)

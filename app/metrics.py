from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

REQUEST_REGISTRY = CollectorRegistry()
HTTP_REQUESTS = Counter(
    "sklad_http_requests_total",
    "Completed HTTP requests.",
    labelnames=("method", "path", "status"),
    registry=REQUEST_REGISTRY,
)
HTTP_ERRORS = Counter(
    "sklad_http_errors_total",
    "Completed HTTP requests with a 4xx or 5xx response.",
    labelnames=("method", "path", "status"),
    registry=REQUEST_REGISTRY,
)
HTTP_DURATION = Histogram(
    "sklad_http_request_duration_seconds",
    "HTTP request duration in seconds.",
    labelnames=("method", "path"),
    registry=REQUEST_REGISTRY,
)


def observe_request(method: str, path: str, status: int, elapsed: float) -> None:
    HTTP_REQUESTS.labels(method, path, status).inc()
    HTTP_DURATION.labels(method, path).observe(elapsed)
    if status >= 400:
        HTTP_ERRORS.labels(method, path, status).inc()


def render_metrics(needs_order: int | None) -> bytes:
    # Отдельный реестр на каждый сбор, чтобы состояния параллельных запросов не смешивались.
    sample = CollectorRegistry()
    Gauge(
        "sklad_app_ready",
        "Whether the application can query warehouse data.",
        registry=sample,
    ).set(int(needs_order is not None))
    if needs_order is not None:
        Gauge(
            "sklad_materials_needing_order",
            "Materials whose stock is below the minimum.",
            registry=sample,
        ).set(needs_order)
    return generate_latest(REQUEST_REGISTRY) + generate_latest(sample)

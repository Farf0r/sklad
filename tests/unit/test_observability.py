import io
import json
import logging
import re
from secrets import token_urlsafe
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy.exc import OperationalError

from app.database import get_db
from app.logging_config import JsonLogFormatter, RequestIdFilter
from app.main import app


@pytest.fixture
def stats_client(monkeypatch):
    db = Mock()
    db.execute.return_value.scalar_one.return_value = 3
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    with TestClient(app) as client:
        yield client, db


@pytest.fixture
def journal():
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(JsonLogFormatter())
    handler.addFilter(RequestIdFilter())
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        yield output
    finally:
        root.removeHandler(handler)


def samples(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    return {
        (sample.name, tuple(sorted(sample.labels.items()))): sample.value
        for family in text_string_to_metric_families(response.text)
        for sample in family.samples
    }


def metric_value(data, name, **labels):
    return data.get((name, tuple(sorted(labels.items()))), 0)


def test_metrics_counts_requests_errors_and_latency(stats_client):
    client, _ = stats_client
    before = samples(client.get("/metrics"))
    assert client.get("/version").status_code == 200
    assert client.get("/missing-test-route").status_code == 404
    after = samples(client.get("/metrics"))
    for metric, labels in [
        ("sklad_http_requests_total", {"method": "GET", "path": "/version", "status": "200"}),
        ("sklad_http_errors_total", {"method": "GET", "path": "unmatched", "status": "404"}),
        ("sklad_http_request_duration_seconds_count", {"method": "GET", "path": "/version"}),
    ]:
        assert metric_value(after, metric, **labels) == metric_value(before, metric, **labels) + 1
    assert metric_value(after, "sklad_app_ready") == 1
    assert metric_value(after, "sklad_materials_needing_order") == 3
    assert not any(("path", "/metrics") in labels for _, labels in after)


def test_metrics_exposes_readiness_when_database_is_unavailable(stats_client, journal):
    client, db = stats_client
    db.execute.side_effect = OperationalError("statement", {}, OSError("private-error-detail"))

    assert client.get("/health").status_code == 503
    response = client.get("/metrics")
    data = samples(response)
    assert ("sklad_app_ready", ()) in data
    assert metric_value(data, "sklad_app_ready") == 0
    assert ("sklad_materials_needing_order", ()) not in data
    events = [json.loads(line) for line in journal.getvalue().splitlines()]
    assert {"db_unavailable", "metrics_db_error"} <= {event["event"] for event in events}
    assert "private-error-detail" not in journal.getvalue()


def test_auth_log_keeps_request_id_without_credentials(stats_client, journal, monkeypatch):
    client, _ = stats_client
    monkeypatch.setattr("app.routers.auth.authenticate", lambda *_: None)
    sample_value = token_urlsafe(12)
    response = client.post(
        f"/api/auth/login?key={sample_value}",
        headers={"X-Request-ID": "lr8-test", "Authorization": f"Bearer {sample_value}"},
        json={"username": sample_value, "password": sample_value},
    )
    assert response.status_code == 401
    assert response.headers["X-Request-ID"] == "lr8-test"
    events = [json.loads(line) for line in journal.getvalue().splitlines()]
    request_log = next(event for event in events if event["event"] == "http_request")
    assert request_log["request_id"] == "lr8-test"
    assert request_log["path"] == "/api/auth/login"
    assert request_log["status"] == 401
    assert request_log["level"] == "WARNING"
    assert request_log["result"] == "client_error"
    assert request_log["time"].endswith("+00:00")
    assert sample_value not in journal.getvalue()


def test_invalid_request_id_and_exception_details_are_not_logged(
    stats_client, journal, monkeypatch
):
    client, _ = stats_client

    def fail(*_args):
        raise ValueError("private-error-detail")

    monkeypatch.setattr("app.routers.auth.authenticate", fail)
    response = client.post(
        "/api/auth/login",
        headers={"X-Request-ID": "private/request/id"},
        json={"username": "demo", "password": token_urlsafe(12)},
    )
    assert response.status_code == 500
    assert re.fullmatch(r"[a-f0-9]{12}", response.headers["X-Request-ID"])
    events = [json.loads(line) for line in journal.getvalue().splitlines()]
    error = next(event for event in events if event["event"] == "request_exception")
    assert error["error_type"] == "ValueError"
    assert error["request_id"] == response.headers["X-Request-ID"]
    assert "private-error-detail" not in journal.getvalue()
    assert "private/request/id" not in journal.getvalue()

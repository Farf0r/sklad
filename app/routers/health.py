import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app import __version__
from app.config import settings
from app.deps import DbSession
from app.metrics import render_metrics
from app.services.materials import count_materials_needing_order

logger = logging.getLogger(__name__)

api = APIRouter(tags=["Служебное"])


@api.get("/version")
def version():
    return {"version": __version__, "commit": settings.release_commit}


@api.get("/health")
def health(db: DbSession):
    try:
        db.execute(text("SELECT 1"))
    except Exception as error:
        logger.error(
            "проверка работоспособности: БД недоступна",
            extra={
                "event": "db_unavailable",
                "path": "/health",
                "error_type": type(error).__name__,
            },
        )
        return JSONResponse(
            status_code=503,
            content={"status": "error", "db": "unavailable", "version": __version__},
        )
    return {"status": "ok", "db": "ok", "version": __version__}


@api.get("/metrics", include_in_schema=False)
def metrics(db: DbSession):
    try:
        needs_order = count_materials_needing_order(db)
    except SQLAlchemyError as error:
        logger.warning(
            "метрики склада недоступны",
            extra={
                "event": "metrics_db_error",
                "path": "/metrics",
                "error_type": type(error).__name__,
            },
        )
        needs_order = None
    return Response(render_metrics(needs_order), headers={"Content-Type": CONTENT_TYPE_LATEST})

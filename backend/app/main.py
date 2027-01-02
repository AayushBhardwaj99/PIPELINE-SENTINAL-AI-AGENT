import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from threading import BoundedSemaphore

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import sessionmaker

from app.api.v1.router import router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import build_engine
from app.schemas.health import ApplicationInfo

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging("DEBUG" if settings.debug else settings.log_level)
        engine = build_engine(settings.db_url)
        app.state.session_factory = sessionmaker(engine)
        app.state.execution_slots = BoundedSemaphore(2)
        logger.info("application_started")
        try:
            yield
        finally:
            engine.dispose()
            logger.info("application_stopped")

    app = FastAPI(
        title=f"{settings.app_name} API",
        description="AI-powered integration observability and troubleshooting platform",
        version=settings.app_version,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[str(origin).rstrip("/") for origin in settings.cors_origins],
        allow_methods=["GET", "POST", "PUT"],
    )

    @app.middleware("http")
    async def safe_errors(request: Request, call_next):
        try:
            response = await call_next(request)
        except Exception:
            logger.error("unhandled_request_error")
            return JSONResponse({"detail": "Internal server error"}, status_code=500)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/", tags=["System"])
    async def root() -> ApplicationInfo:
        return ApplicationInfo(name=settings.app_name, version=settings.app_version)

    app.include_router(router)
    return app


app = create_app()

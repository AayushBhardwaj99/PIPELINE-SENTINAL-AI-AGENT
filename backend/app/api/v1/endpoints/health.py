from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.session import database_available, get_session
from app.schemas.health import AIStatus, DatabaseStatus, Liveness, Readiness, SystemStatus

router = APIRouter()
DatabaseSession = Annotated[Session, Depends(get_session)]


@router.get("/health/live")
async def live() -> Liveness:
    return Liveness()


@router.get("/health/ready", responses={503: {"model": Readiness}})
def ready(response: Response, session: DatabaseSession) -> Readiness:
    if not database_available(session):
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return Readiness(status="not_ready", database="disconnected")
    return Readiness(status="ready", database="connected")


@router.get("/system/status")
def system_status(request: Request, session: DatabaseSession) -> SystemStatus:
    settings: Settings = request.app.state.settings
    return SystemStatus(
        application=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        database=DatabaseStatus(
            status="connected" if database_available(session) else "disconnected"
        ),
        ai=AIStatus(provider=settings.llm_provider, configured=settings.gemini_configured),
    )

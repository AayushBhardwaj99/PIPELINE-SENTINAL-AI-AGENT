from fastapi import APIRouter

from app.api.v1.endpoints import etl, health

router = APIRouter(prefix="/api/v1")
router.include_router(health.router, tags=["System"])
router.include_router(etl.router, tags=["Financial ETL"])

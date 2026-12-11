from fastapi import APIRouter

from app.api.v1.claims import router as claims_router
from app.api.v1.reports import router as reports_router
from app.api.v1.repositories import router as repositories_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(reports_router)
api_v1_router.include_router(claims_router)
api_v1_router.include_router(repositories_router)

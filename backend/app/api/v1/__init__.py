from fastapi import APIRouter

from app.api.v1.analysis import router as analysis_router
from app.api.v1.ask import router as ask_router
from app.api.v1.auth import router as auth_router
from app.api.v1.billing import router as billing_router
from app.api.v1.cleaning import router as cleaning_router
from app.api.v1.compare import router as compare_router
from app.api.v1.connectors import router as connectors_router
from app.api.v1.conversations import router as conversations_router
from app.api.v1.dashboards import router as dashboards_router
from app.api.v1.datasets import router as datasets_router
from app.api.v1.demo import router as demo_router
from app.api.v1.health import router as health_router
from app.api.v1.metrics import router as metrics_router
from app.api.v1.models import router as models_router
from app.api.v1.privacy import router as privacy_router
from app.api.v1.providers import router as providers_router
from app.api.v1.sharing import router as sharing_router
from app.api.v1.usage import router as usage_router

api_router = APIRouter()
api_router.include_router(analysis_router)
api_router.include_router(ask_router)
api_router.include_router(auth_router)
api_router.include_router(billing_router)
api_router.include_router(cleaning_router)
api_router.include_router(compare_router)
api_router.include_router(connectors_router)
api_router.include_router(conversations_router)
api_router.include_router(dashboards_router)
api_router.include_router(datasets_router)
api_router.include_router(demo_router)
api_router.include_router(health_router)
api_router.include_router(privacy_router)
api_router.include_router(providers_router)
api_router.include_router(metrics_router)
api_router.include_router(models_router)
api_router.include_router(sharing_router)
api_router.include_router(usage_router)

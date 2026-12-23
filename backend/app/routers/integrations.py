from fastapi import APIRouter

from app.schemas import IntegrationCapability
from app.services.providers.publishing import list_all_integrations

router = APIRouter(prefix="/api/integrations", tags=["phase6-integrations"])


@router.get("", response_model=list[IntegrationCapability])
def get_integrations() -> list[IntegrationCapability]:
    return list_all_integrations()

from fastapi import APIRouter

from app.services.image_generation.meta_ai_client import MetaAiClient, MetaAiConnectionReport

router = APIRouter(prefix="/api/browser", tags=["browser-connection-test"])


@router.post("/meta-ai/connection-test", response_model=MetaAiConnectionReport)
async def run_meta_ai_connection_test() -> MetaAiConnectionReport:
    """Safely connect to Chrome and inspect https://www.meta.ai/ without generating images."""
    return await MetaAiClient().inspect_connection()

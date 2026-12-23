from fastapi import APIRouter, HTTPException

from app.services.image_generation.browser_manager import (
    BrowserConnectionError,
    close_manual_login_session,
    get_manual_login_status,
    open_manual_login_session,
)
from app.services.image_generation.meta_ai_client import (
    META_AI_URL,
    MetaAiClient,
    MetaAiConnectionReport,
    MetaAiImageGenerationReport,
    MetaAiImageGenerationRequest,
)

router = APIRouter(prefix="/api/browser", tags=["browser-connection-test"])


@router.post("/meta-ai/connection-test", response_model=MetaAiConnectionReport)
async def run_meta_ai_connection_test() -> MetaAiConnectionReport:
    """Safely connect to Chrome and inspect https://www.meta.ai/ without generating images."""
    return await MetaAiClient().inspect_connection()


@router.get("/meta-ai/login-session/status")
def manual_login_status() -> dict[str, str | bool]:
    """Check whether the automation Chrome profile is currently open for manual login."""
    return get_manual_login_status()


@router.post("/meta-ai/login-session/open")
async def manual_login_open() -> dict[str, str | bool]:
    """Open visible Chrome on the isolated automation profile at https://www.meta.ai/ for manual sign-in."""
    try:
        return await open_manual_login_session(META_AI_URL)
    except BrowserConnectionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/meta-ai/login-session/close")
async def manual_login_close() -> dict[str, str | bool]:
    """Close the manual login Chrome session cleanly so connection-test can use the profile."""
    return await close_manual_login_session()


@router.post("/meta-ai/generate-image", response_model=MetaAiImageGenerationReport)
async def generate_single_meta_ai_image(
    payload: MetaAiImageGenerationRequest,
) -> MetaAiImageGenerationReport:
    """Generate and download ONE test image from Meta AI using the authenticated profile."""
    return await MetaAiClient().generate_single_image(
        prompt=payload.prompt,
        timeout_seconds=payload.timeout_seconds,
    )

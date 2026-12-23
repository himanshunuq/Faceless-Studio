from abc import ABC, abstractmethod
from app.config import settings
from app.schemas import IntegrationCapability


class PublishingProvider(ABC):
    """Abstract interface for future official social publishing integrations (Phase 6)."""

    @abstractmethod
    def info(self) -> IntegrationCapability:
        raise NotImplementedError


def list_all_integrations() -> list[IntegrationCapability]:
    """Return honest capability & authorization status for all Phase 6 integrations."""
    return [
        IntegrationCapability(
            id="youtube_data_api",
            name="YouTube Data API v3 (Shorts)",
            category="publishing",
            official_api_available=True,
            auth_method="OAuth 2.0 (YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET)",
            configured=bool(settings.youtube_client_id),
            notes="Manual upload recommended initially. Official OAuth2 upload supported in Phase 6.",
        ),
        IntegrationCapability(
            id="meta_graph_api",
            name="Instagram & Facebook Reels (Meta Graph API)",
            category="publishing",
            official_api_available=True,
            auth_method="OAuth 2.0 + Business/Creator Account (META_APP_ID / META_APP_SECRET)",
            configured=bool(settings.meta_app_id),
            notes="Requires Meta App Review & Business/Creator account; manual publish used initially.",
        ),
        IntegrationCapability(
            id="meta_ai_web",
            name="Meta AI / Muse AI Image Generation",
            category="ai_provider",
            official_api_available=False,
            auth_method="Web UI only (no official public consumer API)",
            configured=False,
            notes="Use copyable scene prompts in Storyboard Studio and manually import resulting images.",
        ),
        IntegrationCapability(
            id="google_flow_veo",
            name="Google Flow / Veo Image-to-Video",
            category="ai_provider",
            official_api_available=False,
            auth_method="Web UI / Limited Vertex AI quota",
            configured=False,
            notes="Copy image-to-video prompts and upload clips manually in Video Clips Library.",
        ),
        IntegrationCapability(
            id="gemini_text_api",
            name="Google Gemini Text API",
            category="ai_provider",
            official_api_available=True,
            auth_method="API Key (GEMINI_API_KEY)",
            configured=bool(settings.gemini_api_key),
            notes="Free-tier rate limits apply via Google AI Studio; falls back to local scaffold if unset.",
        ),
        IntegrationCapability(
            id="multi_agent_studio",
            name="Multi-Agent Content Orchestrator",
            category="agent",
            official_api_available=True,
            auth_method="Internal modular service boundary",
            configured=True,
            notes="Modular routers & provider interfaces ready for Topic, Script, QA, and Scheduler agents.",
        ),
    ]

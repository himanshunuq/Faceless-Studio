from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    app_name: str = "AI Faceless Video Creation Studio"
    app_env: str = "development"
    backend_host: str = "127.0.0.1"
    backend_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    database_url: str = "sqlite:///./studio.db"
    media_root: str = "./media_storage"

    # Provider keys (optional in Phase 1; never hardcoded)
    ai_text_provider: str = "none"
    openai_api_key: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-flash-lite-latest"
    gemini_timeout_seconds: float = 45.0
    gemini_max_retries: int = 2
    groq_api_key: str = ""

    tts_provider: str = "piper"  # piper | indic_parler
    tts_voice: str = "hi_IN-rohan-medium"
    tts_model_path: str = ""
    elevenlabs_api_key: str = ""

    # Phase 6: Future Official Publishing OAuth2 credentials
    youtube_client_id: str = ""
    meta_app_id: str = ""

    # Browser Automation Connection Settings (Meta AI inspection)
    chrome_cdp_url: str = ""
    chrome_executable_path: str = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    chrome_profile_dir: str = str(Path.home() / "chrome-flow-profile")
    browser_headless: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def media_root_path(self) -> Path:
        return Path(self.media_root).resolve()


settings = Settings()
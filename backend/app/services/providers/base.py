from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class ProviderCapability:
    """Documents official API availability, auth, and free-tier constraints."""

    name: str
    has_official_api: bool
    auth_method: str
    free_tier_notes: str
    manual_fallback_required: bool


class TextGenerationProvider(ABC):
    """Abstract interface for topic, script, and prompt generation (Phase 2)."""

    @abstractmethod
    def capability(self) -> ProviderCapability:
        raise NotImplementedError

    @abstractmethod
    async def generate_text(self, prompt: str) -> str:
        raise NotImplementedError


class TTSProvider(ABC):
    """Abstract interface for Hindi/English voiceover generation (Phase 4)."""

    @abstractmethod
    def capability(self) -> ProviderCapability:
        raise NotImplementedError

    @abstractmethod
    async def synthesize(self, text: str, language: str, output_path: str) -> str:
        raise NotImplementedError

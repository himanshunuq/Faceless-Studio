import asyncio
from dataclasses import dataclass, field
import time
import httpx

from app.config import settings
from app.services.providers.text_providers import _extract_json_block


@dataclass
class AgentUsageStats:
    calls: int = 0
    successes: int = 0
    failures: int = 0
    last_error: str = ""
    last_latency_ms: int = 0


class SharedGeminiService:
    """Centralized Gemini client with shared API key, rate-limit cooldown, retries, and per-agent tracking."""

    def __init__(self) -> None:
        self._usage: dict[str, AgentUsageStats] = {}
        self._last_call_ts: float = 0.0
        self._min_interval_seconds: float = 0.5

    def get_usage_report(self) -> dict[str, dict]:
        return {
            agent: {
                "calls": s.calls,
                "successes": s.successes,
                "failures": s.failures,
                "last_error": s.last_error,
                "last_latency_ms": s.last_latency_ms,
            }
            for agent, s in self._usage.items()
        }

    async def generate_json(self, agent_name: str, prompt: str) -> tuple[dict | list | None, str]:
        """
        Call Gemini generateContent using the shared API key.
        Returns (parsed_json_or_none, status_or_error_message).
        """
        stats = self._usage.setdefault(agent_name, AgentUsageStats())
        stats.calls += 1

        if not settings.gemini_api_key:
            stats.failures += 1
            stats.last_error = "GEMINI_API_KEY not configured"
            return None, stats.last_error

        # Simple rate-limit pacing
        elapsed = time.monotonic() - self._last_call_ts
        if elapsed < self._min_interval_seconds:
            await asyncio.sleep(self._min_interval_seconds - elapsed)

        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }

        models_to_try = [settings.gemini_model]
        if settings.gemini_model != "gemini-flash-lite-latest":
            models_to_try.append("gemini-flash-lite-latest")

        last_err = ""
        start = time.monotonic()
        for model_name in models_to_try:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model_name}:generateContent"
            )
            for attempt in range(settings.gemini_max_retries + 1):
                try:
                    self._last_call_ts = time.monotonic()
                    async with httpx.AsyncClient(timeout=settings.gemini_timeout_seconds) as client:
                        resp = await client.post(url, params={"key": settings.gemini_api_key}, json=payload)

                    if resp.status_code == 402:
                        last_err = "HTTP 402 Payment Required: Google AI Studio prepayment credits depleted."
                        stats.failures += 1
                        stats.last_error = last_err
                        stats.last_latency_ms = int((time.monotonic() - start) * 1000)
                        return None, last_err
                    if resp.status_code in (429, 500, 502, 503) and attempt < settings.gemini_max_retries:
                        await asyncio.sleep(1.0 * (attempt + 1))
                        continue
                    if resp.status_code == 429 and model_name != models_to_try[-1]:
                        last_err = f"HTTP 429 on {model_name}; retrying with fallback model"
                        break

                    resp.raise_for_status()
                    data = resp.json()
                    raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
                    parsed = _extract_json_block(raw_text)
                    if parsed is None:
                        stats.failures += 1
                        stats.last_error = f"JSON parse failed. Raw snippet: {raw_text[:240]}"
                        stats.last_latency_ms = int((time.monotonic() - start) * 1000)
                        return None, stats.last_error
                    stats.successes += 1
                    stats.last_error = ""
                    stats.last_latency_ms = int((time.monotonic() - start) * 1000)
                    return parsed, "ok"
                except Exception as exc:
                    last_err = re.sub(r"(key=)[^&\s'\"]+", r"\1***", str(exc))
                    if attempt < settings.gemini_max_retries:
                        await asyncio.sleep(0.8 * (attempt + 1))

        stats.failures += 1
        stats.last_error = last_err
        stats.last_latency_ms = int((time.monotonic() - start) * 1000)
        return None, last_err


shared_gemini_service = SharedGeminiService()

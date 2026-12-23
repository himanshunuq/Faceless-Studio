from datetime import datetime, timezone
from pathlib import Path
from pydantic import BaseModel

from app.config import settings
from app.services.image_generation.browser_manager import BrowserConnectionError, BrowserManager

META_AI_URL = "https://www.meta.ai/"


class MetaAiConnectionReport(BaseModel):
    browser_connected: bool
    browser_mode: str  # cdp | persistent_profile | none
    meta_ai_page_loaded: bool
    login_detected: bool
    prompt_input_detected: bool
    prompt_input_selector: str = ""
    access_restriction_detected: bool = False
    restriction_type: str = ""
    diagnostic_reason: str = ""
    error_message: str = ""
    screenshot_path: str = ""


class MetaAiClient:
    """Read-only Meta AI connection & DOM inspection client (no image generation or scraping)."""

    def __init__(self, browser_manager: BrowserManager | None = None) -> None:
        self.browser_manager = browser_manager or BrowserManager()

    async def inspect_connection(self, timeout_ms: int = 20000) -> MetaAiConnectionReport:
        session = None
        browser_connected = False
        browser_mode = "none"
        page_loaded = False
        login_detected = False
        prompt_detected = False
        prompt_selector = ""
        restriction_detected = False
        restriction_type = ""
        screenshot_rel = ""
        error_msg = ""

        try:
            session = await self.browser_manager.connect()
            browser_connected = True
            browser_mode = session.mode
            page = session.page

            try:
                await page.goto(META_AI_URL, wait_until="domcontentloaded", timeout=timeout_ms)
                await page.wait_for_timeout(2500)
                page_loaded = True
            except Exception as exc:
                return MetaAiConnectionReport(
                    browser_connected=True,
                    browser_mode=browser_mode,
                    meta_ai_page_loaded=False,
                    login_detected=False,
                    prompt_input_detected=False,
                    error_message=f"Timed out or failed loading {META_AI_URL}: {exc}",
                )

            # Capture debug screenshot safely (no auth tokens exposed)
            debug_dir = settings.media_root_path / "debug"
            debug_dir.mkdir(parents=True, exist_ok=True)
            ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            shot_file = debug_dir / f"meta_ai_connection_{ts}.png"
            await page.screenshot(path=str(shot_file), full_page=False)
            screenshot_rel = f"/media/debug/{shot_file.name}"

            # Detect login state
            login_buttons = page.locator(
                "button:has-text('Log in'), button:has-text('Sign in'), a:has-text('Log in'), button:has-text('Continue with')"
            )
            has_login_cta = (await login_buttons.count()) > 0
            login_detected = not has_login_cta

            # Inspect prompt input using robust accessible roles & attributes
            candidate_selectors = [
                'textarea[placeholder*="Ask" i]',
                'textarea[placeholder*="Imagine" i]',
                'textarea[placeholder*="Describe" i]',
                'div[contenteditable="true"][role="textbox"]',
                'textarea[aria-label]',
                'div[contenteditable="true"]',
                "textarea",
            ]
            for sel in candidate_selectors:
                loc = page.locator(sel).first
                if await loc.count() > 0 and await loc.is_visible():
                    prompt_detected = True
                    prompt_selector = sel
                    break

            # Inspect visible text for explicit CAPTCHA / rate limit / blocking errors
            body_text = (await page.locator("body").inner_text(timeout=5000)).lower()
            diagnostic_reason = ""

            if any(tok in body_text for tok in ("captcha", "verify you are human", "security check")):
                restriction_detected = True
                restriction_type = "captcha"
                error_msg = "CAPTCHA or human verification detected on Meta AI. Manual intervention required."
                diagnostic_reason = "Explicit CAPTCHA or human-verification prompt detected in visible page text."
            elif any(tok in body_text for tok in ("rate limit", "too many requests")) and not prompt_detected:
                restriction_detected = True
                restriction_type = "rate_limit"
                error_msg = "Rate limit notice detected on Meta AI."
                diagnostic_reason = "Rate-limit text detected and prompt input is unavailable."
            elif any(tok in body_text for tok in ("access denied", "this page isn't available", "something went wrong")) and not prompt_detected:
                restriction_detected = True
                restriction_type = "page_error"
                error_msg = "Meta AI returned a blocking error or access restriction page."
                diagnostic_reason = "Blocking error/restriction text detected and no usable prompt input was found."
            elif not prompt_detected:
                if has_login_cta:
                    restriction_detected = True
                    restriction_type = "login_required"
                    error_msg = "Meta AI login required before prompt input is available. Sign in manually in the automation profile."
                    diagnostic_reason = "Login CTA is visible and prompt input is unavailable."
                else:
                    error_msg = "Meta AI loaded, but prompt input element was not found."
                    diagnostic_reason = "No blocking error text found, but none of the prompt input selectors were visible."
            else:
                diagnostic_reason = (
                    f"Meta AI page is usable: prompt input '{prompt_selector}' is visible"
                    + (" (authenticated)." if login_detected else " (login CTA also present).")
                )

            return MetaAiConnectionReport(
                browser_connected=browser_connected,
                browser_mode=browser_mode,
                meta_ai_page_loaded=page_loaded,
                login_detected=login_detected,
                prompt_input_detected=prompt_detected,
                prompt_input_selector=prompt_selector,
                access_restriction_detected=restriction_detected,
                restriction_type=restriction_type,
                diagnostic_reason=diagnostic_reason,
                error_message=error_msg,
                screenshot_path=screenshot_rel,
            )
        except BrowserConnectionError as exc:
            return MetaAiConnectionReport(
                browser_connected=False,
                browser_mode="none",
                meta_ai_page_loaded=False,
                login_detected=False,
                prompt_input_detected=False,
                error_message=str(exc),
            )
        finally:
            await self.browser_manager.close(session)

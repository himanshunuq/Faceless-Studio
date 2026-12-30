import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import struct
import tempfile
from pydantic import BaseModel, Field

from app.config import settings
from app.services.image_generation.browser_manager import (
    BrowserConnectionError,
    BrowserManager,
    BrowserSession,
)

META_AI_URL = "https://www.meta.ai/"


def validate_image_bytes(data: bytes) -> tuple[str, int, int]:
    """Validate PNG/JPEG/WebP magic bytes and extract (ext, width, height)."""
    if len(data) < 24:
        raise ValueError("Downloaded file is too small to be a valid image.")

    # PNG
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        width, height = struct.unpack(">II", data[16:24])
        return "png", width, height

    # WebP
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        chunk = data[12:16]
        if chunk == b"VP8X" and len(data) >= 30:
            w = 1 + int.from_bytes(data[24:27], "little")
            h = 1 + int.from_bytes(data[27:30], "little")
            return "webp", w, h
        if chunk == b"VP8L" and len(data) >= 25:
            bits = int.from_bytes(data[21:25], "little")
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
            return "webp", w, h
        if chunk == b"VP8 " and len(data) >= 30:
            w = int.from_bytes(data[26:28], "little") & 0x3FFF
            h = int.from_bytes(data[28:30], "little") & 0x3FFF
            return "webp", w, h
        return "webp", 0, 0

    # JPEG
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                break
            marker = data[i + 1]
            i += 2
            if marker in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", data[i + 3 : i + 7])
                return "jpg", w, h
            if marker == 0xD9 or marker == 0xDA:
                break
            seg_len = struct.unpack(">H", data[i : i + 2])[0]
            i += seg_len
        return "jpg", 0, 0

    raise ValueError("Downloaded bytes are not a supported PNG, JPEG, or WebP image.")


class MetaAiImageGenerationRequest(BaseModel):
    prompt: str = Field(..., min_length=3)
    timeout_seconds: int = Field(default=60, ge=15, le=180)


class MetaAiImageGenerationReport(BaseModel):
    status: str  # completed | failed
    prompt: str
    image_path: str = ""
    metadata_path: str = ""
    image_format: str = ""
    width: int = 0
    height: int = 0
    file_size_bytes: int = 0
    error_message: str = ""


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

    async def generate_single_image(
        self,
        prompt: str,
        timeout_seconds: int = 60,
        output_dir: Path | None = None,
        public_url_prefix: str | None = None,
        reuse_session: BrowserSession | None = None,
        extra_metadata: dict | None = None,
        file_prefix: str = "image",
    ) -> MetaAiImageGenerationReport:
        """
        Submit ONE prompt to Meta AI, wait for the generated image, download and validate it.
        Saves without overwriting existing files.
        """
        session = reuse_session
        owns_session = reuse_session is None
        target_dir = output_dir or (settings.media_root_path / "output" / "image_generation_test")
        target_dir.mkdir(parents=True, exist_ok=True)
        url_prefix = (public_url_prefix or "/media/output/image_generation_test").rstrip("/")

        try:
            if session is None:
                session = await self.browser_manager.connect()
            page = session.page

            await page.goto(META_AI_URL, wait_until="domcontentloaded", timeout=25000)
            await page.wait_for_timeout(4500)

            # Locate visible prompt input
            prompt_loc = None
            for sel in (
                'div[contenteditable="true"][role="textbox"]',
                'textarea[placeholder*="Ask" i]',
                'textarea[placeholder*="Imagine" i]',
                'textarea[placeholder*="Describe" i]',
                'textarea[aria-label]',
                'div[contenteditable="true"]',
                "textarea",
            ):
                loc = page.locator(sel).first
                if await loc.count() > 0 and await loc.is_visible():
                    prompt_loc = loc
                    break

            if prompt_loc is None:
                return MetaAiImageGenerationReport(
                    status="failed",
                    prompt=prompt,
                    error_message="Meta AI prompt input not found. Ensure the automation profile is signed in.",
                )

            # Snapshot ALL existing image srcs/currentSrcs AFTER page settles
            # so lazy-loaded previous-project images (e.g. old Scene 1) are never mistaken for new outputs.
            existing_srcs: set[str] = set()
            imgs_before = page.locator("img")
            for i in range(await imgs_before.count()):
                el = imgs_before.nth(i)
                src = await el.get_attribute("src") or ""
                if src:
                    existing_srcs.add(src)
                try:
                    csrc = await el.evaluate("e => e.currentSrc || ''")
                    if isinstance(csrc, str) and csrc:
                        existing_srcs.add(csrc)
                except Exception:
                    pass

            # Enter prompt and submit
            await prompt_loc.click()
            await prompt_loc.fill(prompt)
            await page.wait_for_timeout(300)
            await prompt_loc.press("Enter")

            # Poll for a newly generated large image
            new_img_src = ""
            deadline_ms = timeout_seconds * 1000
            elapsed_ms = 0
            poll_interval_ms = 1500

            while elapsed_ms < deadline_ms:
                await page.wait_for_timeout(poll_interval_ms)
                elapsed_ms += poll_interval_ms

                body_text = (await page.locator("body").inner_text(timeout=3000)).lower()
                if any(tok in body_text for tok in ("captcha", "verify you are human")):
                    return MetaAiImageGenerationReport(
                        status="failed",
                        prompt=prompt,
                        error_message="CAPTCHA detected during image generation.",
                    )
                if any(tok in body_text for tok in ("rate limit", "too many requests")):
                    return MetaAiImageGenerationReport(
                        status="failed",
                        prompt=prompt,
                        error_message="Rate limit reached on Meta AI.",
                    )
                if any(
                    tok in body_text
                    for tok in (
                        "i couldn't generate that image",
                        "couldn't generate that image",
                        "unable to generate that image",
                        "i can't generate that image",
                    )
                ):
                    return MetaAiImageGenerationReport(
                        status="failed",
                        prompt=prompt,
                        error_message=(
                            "Meta AI refused to generate this image (policy or copyrighted character name). "
                            "Sanitize character names / sensitive phrasing and retry."
                        ),
                    )

                expect_vertical = "9:16" in (prompt or "") or "vertical" in (prompt or "").lower()
                imgs_now = page.locator("img")
                count = await imgs_now.count()
                for i in range(count - 1, -1, -1):
                    img = imgs_now.nth(i)
                    # Never grab stale thumbnails from sidebar/pinned chat history
                    in_sidebar = False
                    try:
                        in_sidebar = bool(
                            await img.evaluate(
                                "el => Boolean(el.closest('nav, aside, [role=\"navigation\"], [aria-label*=\"history\" i], [aria-label*=\"sidebar\" i]'))"
                            )
                        )
                    except Exception:
                        in_sidebar = False
                    if in_sidebar:
                        continue
                    src = await img.get_attribute("src") or ""
                    try:
                        csrc_raw = await img.evaluate("e => e.currentSrc || ''")
                        csrc = csrc_raw if isinstance(csrc_raw, str) else ""
                    except Exception:
                        csrc = ""
                    candidate = src or csrc
                    if not candidate or candidate in existing_srcs or (csrc and csrc in existing_srcs):
                        continue
                    dims = await img.evaluate(
                        "el => ({w: el.naturalWidth || 0, h: el.naturalHeight || 0})"
                    )
                    if dims["w"] < 256 or dims["h"] < 256:
                        continue
                    # Reject square/landscape pinned images when we explicitly requested vertical 9:16
                    if expect_vertical and dims["h"] <= dims["w"]:
                        continue
                    new_img_src = candidate
                    break
                if new_img_src:
                    break

            if not new_img_src:
                return MetaAiImageGenerationReport(
                    status="failed",
                    prompt=prompt,
                    error_message=f"Timed out after {timeout_seconds}s waiting for a generated image.",
                )

            # Download image bytes cleanly
            if new_img_src.startswith("data:image/"):
                _, b64_part = new_img_src.split(",", 1)
                raw_bytes = base64.b64decode(b64_part)
            else:
                resp = await page.request.get(new_img_src, timeout=20000)
                if not resp.ok:
                    return MetaAiImageGenerationReport(
                        status="failed",
                        prompt=prompt,
                        error_message=f"Failed to download generated image (HTTP {resp.status}).",
                    )
                raw_bytes = await resp.body()

            ext, width, height = validate_image_bytes(raw_bytes)

            # Never overwrite existing files
            if file_prefix == "image":
                seq = 1
                while True:
                    candidate = target_dir / f"image_{seq:03d}.{ext}"
                    if not candidate.exists():
                        break
                    seq += 1
            else:
                candidate = target_dir / f"{file_prefix}.{ext}"
                if candidate.exists():
                    seq = 2
                    while True:
                        candidate = target_dir / f"{file_prefix}_v{seq}.{ext}"
                        if not candidate.exists():
                            break
                        seq += 1

            candidate.write_bytes(raw_bytes)
            file_size = candidate.stat().st_size

            # Save metadata.json atomically (never store absolute OS paths or auth tokens)
            meta_file = target_dir / "metadata.json"
            rel_img = f"{url_prefix}/{candidate.name}"
            rel_meta = f"{url_prefix}/metadata.json"
            entry = {
                "prompt": prompt,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "completed",
                "file_name": candidate.name,
                "image_url": rel_img,
                "image_format": ext,
                "width": width,
                "height": height,
                "file_size_bytes": file_size,
            }
            if extra_metadata:
                entry.update(extra_metadata)
            existing_meta: list[dict] = []
            if meta_file.exists():
                try:
                    loaded = json.loads(meta_file.read_text(encoding="utf-8"))
                    if isinstance(loaded, list):
                        existing_meta = loaded
                except Exception:
                    existing_meta = []
            existing_meta.append(entry)
            fd, tmp_name = tempfile.mkstemp(dir=str(target_dir), prefix=".meta_", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(json.dumps(existing_meta, ensure_ascii=False, indent=2))
                os.replace(tmp_name, meta_file)
            except Exception:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
                raise

            return MetaAiImageGenerationReport(
                status="completed",
                prompt=prompt,
                image_path=rel_img,
                metadata_path=rel_meta,
                image_format=ext,
                width=width,
                height=height,
                file_size_bytes=file_size,
            )
        except (BrowserConnectionError, ValueError) as exc:
            return MetaAiImageGenerationReport(
                status="failed",
                prompt=prompt,
                error_message=str(exc),
            )
        except Exception as exc:
            return MetaAiImageGenerationReport(
                status="failed",
                prompt=prompt,
                error_message=f"Image generation failed: {exc}",
            )
        finally:
            if owns_session:
                await self.browser_manager.close(session)

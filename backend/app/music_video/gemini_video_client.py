"""Gemini Web Video Generator Adapter for Music Video Studio.

Automates the exact Gemini Web Video creation flow shown at:
  https://gemini.google.com/app/b809583424f40c34

Exact UI steps:
  1. Open/focus Gemini chat URL (keeps Chrome open if manual login is needed).
  2. Click '+' menu -> 'Create videos' (if 'Videos' chip is not already active).
  3. Aspect ratio dropdown -> 'Portrait (9:16)' or 'Landscape (16:9)'.
  4. Format dropdown -> 'Video' (never 'GIF').
  5. Paste detailed prompt into 'Describe your video' box and submit.
  6. Wait for a NEW generated <video> output, download real MP4 bytes, validate.
  7. Never fake a clip if generation fails, times out, or hits quota.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from pathlib import Path

from app.services.image_generation.browser_manager import BrowserManager
from app.services.video_generation.google_flow_client import (
    extract_video_bytes_in_page,
    validate_video_bytes,
)

logger = logging.getLogger(__name__)

DEFAULT_GEMINI_VIDEO_URL = "https://gemini.google.com/app/b809583424f40c34"


@dataclass
class GeminiVideoResult:
    status: str  # completed | failed
    output_path: str = ""
    file_size_bytes: int = 0
    gemini_url: str = DEFAULT_GEMINI_VIDEO_URL
    error_message: str = ""


class GeminiVideoClient:
    """Replaceable browser adapter for generating video clips via Gemini Web."""

    async def _is_logged_in(self, page) -> bool:
        url = (page.url or "").lower()
        if "accounts.google.com" in url or "signin" in url:
            return False
        box = page.locator(
            'div[contenteditable="true"], textarea[placeholder*="Gemini" i], textarea[placeholder*="video" i], [role="textbox"]'
        ).first
        return (await box.count()) > 0

    async def _wait_for_login(self, page, target_url: str, wait_seconds: int = 180) -> None:
        if await self._is_logged_in(page):
            return
        logger.warning("Gemini Web is not signed in. Keeping browser open up to %ds for manual login.", wait_seconds)
        try:
            await page.bring_to_front()
        except Exception:
            pass
        deadline = asyncio.get_event_loop().time() + wait_seconds
        while asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(2.0)
            if page.is_closed():
                raise RuntimeError("Gemini login window closed before sign-in completed.")
            if await self._is_logged_in(page):
                if target_url.split("?")[0] not in (page.url or ""):
                    await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
                    await asyncio.sleep(2.0)
                return
        raise RuntimeError("Gemini Web is still not signed in after waiting for manual login.")

    async def _ensure_video_mode(self, page, aspect_ratio: str = "9:16") -> None:
        """Select Create videos -> Portrait (9:16) / Landscape (16:9) -> Video format."""
        # 1. Click '+' -> 'Create videos' if the 'Videos' chip is not already active
        videos_chip = page.locator("button:has-text('Videos'), [aria-label*='Videos' i]").first
        if await videos_chip.count() == 0 or not await videos_chip.is_visible():
            plus_btn = page.locator("button[aria-label*='upload' i], button[aria-label*='add' i], button:has-text('+')").first
            if await plus_btn.count() > 0:
                await plus_btn.click()
                await asyncio.sleep(0.5)
                create_vid = page.locator(
                    "[role='menuitem']:has-text('Create videos'), button:has-text('Create videos'), div:has-text('Create videos')"
                ).last
                if await create_vid.count() > 0:
                    await create_vid.click()
                    await asyncio.sleep(0.8)

        # 2. Aspect ratio: Portrait (9:16) or Landscape (16:9)
        want_portrait = "9:16" in (aspect_ratio or "") or "1080x1920" in (aspect_ratio or "") or "portrait" in (aspect_ratio or "").lower()
        target_ratio_label = "Portrait (9:16)" if want_portrait else "Landscape (16:9)"
        ratio_trigger = page.locator("button:has-text('Landscape'), button:has-text('Portrait')").first
        if await ratio_trigger.count() > 0 and await ratio_trigger.is_visible():
            cur_txt = ((await ratio_trigger.inner_text()) or "").lower()
            if (want_portrait and "portrait" not in cur_txt) or (not want_portrait and "landscape" not in cur_txt):
                await ratio_trigger.click()
                await asyncio.sleep(0.4)
                opt = page.locator(f"[role='menuitem']:has-text('{target_ratio_label}'), button:has-text('{target_ratio_label}'), div:has-text('{target_ratio_label}')").last
                if await opt.count() > 0:
                    await opt.click()
                    await asyncio.sleep(0.4)

        # 3. Format: Video (never GIF)
        fmt_trigger = page.locator("button:has-text('Format'), button:has-text('GIF'), button:has-text('Video')").last
        if await fmt_trigger.count() > 0 and await fmt_trigger.is_visible():
            cur_fmt = ((await fmt_trigger.inner_text()) or "").lower()
            if "gif" in cur_fmt or "format" in cur_fmt:
                await fmt_trigger.click()
                await asyncio.sleep(0.4)
                vid_opt = page.locator("[role='menuitem']:has-text('Video'), button:has-text('Video')").first
                if await vid_opt.count() > 0:
                    await vid_opt.click()
                    await asyncio.sleep(0.4)

    async def _list_video_srcs(self, page) -> list[str]:
        return await page.evaluate(
            """() => {
                const out = [];
                for (const v of document.querySelectorAll('video')) {
                    const s = v.currentSrc || v.src || '';
                    if (s) out.push(s);
                }
                return [...new Set(out)];
            }"""
        )

    async def generate_clip(
        self,
        *,
        prompt: str,
        output_file: Path,
        aspect_ratio: str = "9:16",
        gemini_url: str = DEFAULT_GEMINI_VIDEO_URL,
        timeout_seconds: int | None = 0,
    ) -> GeminiVideoResult:
        target_url = (gemini_url or "").strip() or DEFAULT_GEMINI_VIDEO_URL
        output_file.parent.mkdir(parents=True, exist_ok=True)
        mgr = BrowserManager()
        session = await mgr.connect(fallback_to_profile=True)
        page = None
        owns_page = False
        try:
            page = next(
                (p for p in session.context.pages if target_url.split("?")[0] in (p.url or "")),
                None,
            )
            if page is None:
                page = session.page if (session.page and not session.page.is_closed()) else await session.context.new_page()
                owns_page = True
                await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
                await asyncio.sleep(2.5)
            else:
                if session.page and session.page != page and not session.page.is_closed():
                    try:
                        await session.page.close()
                    except Exception:
                        pass
                await page.bring_to_front()
                await asyncio.sleep(0.5)

            await self._wait_for_login(page, target_url=target_url)
            before_srcs = set(await self._list_video_srcs(page))

            await self._ensure_video_mode(page, aspect_ratio=aspect_ratio)

            # Focus 'Describe your video' input box and submit
            box = page.locator(
                'div[contenteditable="true"], textarea[placeholder*="Describe your video" i], textarea[placeholder*="video" i], [role="textbox"]'
            ).first
            if await box.count() == 0:
                return GeminiVideoResult(
                    status="failed",
                    gemini_url=target_url,
                    error_message="Gemini 'Describe your video' prompt box not found.",
                )
            await box.click()
            await asyncio.sleep(0.2)
            await page.keyboard.press("Meta+A")
            await page.keyboard.press("Backspace")
            await page.keyboard.insert_text(prompt)
            await asyncio.sleep(0.4)
            await page.keyboard.press("Enter")

            # Poll until a new generated <video> element appears (timeout_seconds <= 0 waits until ready)
            wait_forever = timeout_seconds is None or timeout_seconds <= 0
            deadline = None if wait_forever else (asyncio.get_event_loop().time() + timeout_seconds)
            new_src = ""
            await asyncio.sleep(8.0)
            while wait_forever or asyncio.get_event_loop().time() < deadline:
                if page.is_closed():
                    return GeminiVideoResult(
                        status="failed",
                        gemini_url=target_url,
                        error_message="Gemini browser tab was closed before video finished generating.",
                    )
                body_low = ""
                try:
                    body_low = (await page.evaluate("() => (document.body.innerText || '').toLowerCase()"))[-1500:]
                except Exception:
                    pass
                if any(
                    tok in body_low
                    for tok in (
                        "quota",
                        "limit reached",
                        "tool call limit",
                        "unable to generate that video",
                        "couldn't create",
                        "can't generate video",
                        "third-party content providers",
                        "interests of third-party",
                    )
                ):
                    if "tool call limit" in body_low or "unable to generate that video" in body_low:
                        msg = "Gemini hit a temporary tool-call limit for this turn. Wait ~15–30s and click Retry (or open a fresh Gemini chat URL)."
                    else:
                        msg = (
                            "Gemini refused due to third-party content/IP filter or quota limit. "
                            "Regenerate with original IP-safe animal characters and retry."
                        )
                    return GeminiVideoResult(
                        status="failed",
                        gemini_url=target_url,
                        error_message=msg,
                    )
                cur_srcs = await self._list_video_srcs(page)
                added = [s for s in cur_srcs if s not in before_srcs]
                if added:
                    new_src = added[-1]
                    break
                await asyncio.sleep(4.0)

            if not new_src:
                return GeminiVideoResult(
                    status="failed",
                    gemini_url=target_url,
                    error_message=f"Timed out after {timeout_seconds}s waiting for Gemini video output.",
                )

            raw_bytes, _ = await extract_video_bytes_in_page(page, new_src)
            ok, reason = validate_video_bytes(raw_bytes)
            if not ok:
                return GeminiVideoResult(
                    status="failed",
                    gemini_url=target_url,
                    error_message=f"Downloaded Gemini output is not a valid MP4: {reason}",
                )

            output_file.write_bytes(raw_bytes)
            logger.info("Saved Gemini video clip (%d bytes) to %s at %s", len(raw_bytes), output_file, datetime.now(timezone.utc).isoformat())
            return GeminiVideoResult(
                status="completed",
                output_path=str(output_file),
                file_size_bytes=len(raw_bytes),
                gemini_url=target_url,
            )
        except Exception as exc:
            return GeminiVideoResult(
                status="failed",
                gemini_url=target_url,
                error_message=str(exc),
            )
        finally:
            if owns_page and page is not None and not page.is_closed():
                try:
                    await page.close()
                except Exception:
                    pass
            if session.owns_browser and session.context:
                try:
                    await session.context.close()
                except Exception:
                    pass
            try:
                if session.playwright:
                    await session.playwright.stop()
            except Exception:
                pass

    async def download_latest_clip(
        self,
        *,
        output_file: Path,
        gemini_url: str = DEFAULT_GEMINI_VIDEO_URL,
    ) -> GeminiVideoResult:
        """Download the latest already-generated <video> from Gemini Web without regenerating."""
        target_url = (gemini_url or "").strip() or DEFAULT_GEMINI_VIDEO_URL
        output_file.parent.mkdir(parents=True, exist_ok=True)
        mgr = BrowserManager()
        session = await mgr.connect(fallback_to_profile=True)
        page = None
        owns_page = False
        try:
            page = next(
                (p for p in session.context.pages if target_url.split("?")[0] in (p.url or "")),
                None,
            )
            if page is None:
                page = session.page if (session.page and not session.page.is_closed()) else await session.context.new_page()
                owns_page = True
                await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
                await asyncio.sleep(3.0)
            else:
                if session.page and session.page != page and not session.page.is_closed():
                    try:
                        await session.page.close()
                    except Exception:
                        pass
                await page.bring_to_front()
                await asyncio.sleep(0.5)

            await self._wait_for_login(page, target_url=target_url)

            # Strategy 1 (fastest, ZERO scrolling): Extract latest <video> src directly via in-page JS
            srcs = await self._list_video_srcs(page)
            if srcs:
                try:
                    raw_bytes, _ = await extract_video_bytes_in_page(page, srcs[-1])
                    ok, _ = validate_video_bytes(raw_bytes)
                    if ok:
                        output_file.write_bytes(raw_bytes)
                        return GeminiVideoResult(
                            status="completed",
                            output_path=str(output_file),
                            file_size_bytes=len(raw_bytes),
                            gemini_url=target_url,
                        )
                except Exception as exc:
                    logger.warning("Direct Gemini <video> src extraction failed: %s", exc)

            # Strategy 2: Hover the latest video container ONCE and click its Download button
            try:
                last_vid = page.locator("video").last
                if await last_vid.count() > 0:
                    await last_vid.scroll_into_view_if_needed(timeout=5000)
                    await last_vid.hover(timeout=5000)
                    await asyncio.sleep(0.5)
            except Exception:
                pass

            dl_loc = page.locator("button[aria-label*='Download video' i], button[aria-label*='Download' i]").last
            if await dl_loc.count() > 0:
                try:
                    async with page.expect_download(timeout=20000) as dl_info:
                        await dl_loc.click(timeout=5000, force=True)
                    dl = await dl_info.value
                    await dl.save_as(str(output_file))
                    raw = output_file.read_bytes()
                    ok, _ = validate_video_bytes(raw)
                    if ok:
                        return GeminiVideoResult(
                            status="completed",
                            output_path=str(output_file),
                            file_size_bytes=len(raw),
                            gemini_url=target_url,
                        )
                except Exception as exc:
                    logger.warning("Gemini hover+download click failed: %s", exc)

            return GeminiVideoResult(
                status="failed",
                gemini_url=target_url,
                error_message="Could not extract the latest generated video from Gemini. Make sure the video finished loading.",
            )
        except Exception as exc:
            return GeminiVideoResult(
                status="failed",
                gemini_url=target_url,
                error_message=str(exc),
            )
        finally:
            if owns_page and page is not None and not page.is_closed():
                try:
                    await page.close()
                except Exception:
                    pass
            if session.owns_browser and session.context:
                try:
                    await session.context.close()
                except Exception:
                    pass
            try:
                if session.playwright:
                    await session.playwright.stop()
            except Exception:
                pass

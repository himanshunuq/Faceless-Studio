import asyncio
import base64
from dataclasses import dataclass
import logging
from pathlib import Path
from typing import Literal

from app.services.video_generation.image_hash import (
    compute_dhash_from_bytes,
    compute_dhash_from_file,
    hamming_distance,
)

logger = logging.getLogger(__name__)


FLOW_URL = "https://flow.google.com/project/c339f1b4-c921-4edc-a7b3-1767c60c288f"
FLOW_ALLOWED_EDITOR_PATH_PREFIXES = ("/fx/tools/flow", "/project/")
FLOW_NON_EDITOR_PATH_PREFIXES = ("/about", "/pricing", "/faq", "/terms", "/privacy")

PROMPT_SELECTORS = [
    "div[role='textbox'][aria-label='What do you want to create?']",
    "[contenteditable='true'][role='textbox']",
    "[role='textbox']",
    "textarea",
]

GENERATE_BUTTON_SELECTORS = [
    "button[aria-label='Start generation']",
    "button:has-text('Generate')",
    "button[aria-label*='Generate' i]",
    "button[aria-label*='Submit' i]",
]

FILE_INPUT_SELECTORS = [
    "input[type='file'][accept*='image']",
    "input[type='file']",
]

DOWNLOAD_BUTTON_SELECTORS = [
    "a[download]",
    "button:has-text('Download')",
    "button[aria-label*='Download' i]",
]


class FlowPreSubmitError(RuntimeError):
    """Raised when an error occurs BEFORE clicking Generate (0 credits spent)."""


class FlowPostSubmitUncertainError(RuntimeError):
    """Raised when an error or timeout occurs AFTER clicking Generate (credits may have been spent)."""

    def __init__(
        self,
        message: str,
        *,
        flow_project_url: str = "",
        generated_video_url: str = "",
        video_url_type: str = "",
    ) -> None:
        super().__init__(message)
        self.flow_project_url = flow_project_url
        self.generated_video_url = generated_video_url
        self.video_url_type = video_url_type


class FlowDownloadError(RuntimeError):
    """Raised when video generation SUCCEEDED (output detected) but downloading/validating bytes failed."""

    def __init__(
        self,
        message: str,
        *,
        flow_project_url: str = "",
        generated_video_url: str = "",
        video_url_type: str = "",
    ) -> None:
        super().__init__(message)
        self.flow_project_url = flow_project_url
        self.generated_video_url = generated_video_url
        self.video_url_type = video_url_type


@dataclass
class FlowGenerationResult:
    video_bytes: bytes
    video_format: str
    generated_video_url: str
    video_url_type: Literal["https", "blob", "data", "unknown"]
    flow_project_url: str
    submission_confirmed: bool = True


def classify_video_url(url: str) -> Literal["https", "blob", "data", "unknown"]:
    low = (url or "").strip().lower()
    if low.startswith("blob:"):
        return "blob"
    if low.startswith("https://") or low.startswith("http://"):
        return "https"
    if low.startswith("data:"):
        return "data"
    return "unknown"


def validate_video_bytes(raw: bytes) -> tuple[bool, str]:
    """Validate MP4/WebM magic bytes and minimum file size."""
    if not raw or len(raw) < 1024:
        return False, "unknown"
    if len(raw) >= 12 and raw[4:8] == b"ftyp":
        return True, "mp4"
    if raw[:4] == b"\x1a\x45\xdf\xa3":
        return True, "webm"
    return False, "unknown"


async def extract_video_bytes_in_page(page, video_url: str) -> tuple[bytes, str]:
    """
    Download/extract video bytes inside the active Playwright page context.

    CRITICAL for blob: URLs: blob:https://labs.google/... URLs exist ONLY in the
    originating tab's memory and die on refresh, tab close, or backend restart.
    Fetching them via in-page fetch() before closing the tab is mandatory.
    """
    url_type = classify_video_url(video_url)

    if url_type == "data" and "," in video_url:
        header, b64 = video_url.split(",", 1)
        raw = base64.b64decode(b64)
        ok, fmt = validate_video_bytes(raw)
        if ok:
            return raw, fmt
        raise RuntimeError("Invalid video bytes in data: URL")

    if url_type == "https":
        try:
            resp = await page.request.get(video_url, timeout=30000)
            if resp.ok:
                raw = await resp.body()
                ok, fmt = validate_video_bytes(raw)
                if ok:
                    return raw, fmt
        except Exception:
            pass

    # For blob: URLs (or https: fallback with in-page credentials/cookies)
    b64_data = await page.evaluate(
        """async (src) => {
            const res = await fetch(src);
            if (!res.ok) throw new Error(`fetch failed: ${res.status}`);
            const buf = await res.arrayBuffer();
            const bytes = new Uint8Array(buf);
            let binary = '';
            const chunk = 0x8000;
            for (let i = 0; i < bytes.length; i += chunk) {
                binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
            }
            return btoa(binary);
        }""",
        video_url,
    )
    raw = base64.b64decode(b64_data)
    ok, fmt = validate_video_bytes(raw)
    if not ok:
        raise RuntimeError(f"Extracted bytes from {url_type} URL failed video signature validation")
    return raw, fmt


class GoogleFlowClient:
    """Automates Google Flow / Veo image-to-video generation with strict credit-safety guarantees."""

    async def _find_first_visible(self, page, selectors: list[str], timeout_ms: int = 4000):
        for sel in selectors:
            loc = page.locator(sel).first
            try:
                if await loc.count() > 0:
                    await loc.wait_for(state="visible", timeout=timeout_ms)
                    return loc
            except Exception:
                continue
        return None

    async def _collect_tile_img_urls(self, page) -> list[str]:
        return await page.evaluate(
            """() => [...document.querySelectorAll("img[src*='flow.google.com/asb']")]
                .map(el => el.src)
                .filter(Boolean)"""
        )

    async def _snapshot_existing_videos(self, page, exclude_urls: set[str] | None = None) -> tuple[set[str], set[str]]:
        """
        Snapshot all existing tile images and mounted <video> URLs BEFORE clicking Generate
        (including hovering top existing tiles) so yesterday's videos can never be mistaken
        for a newly generated video.
        """
        existing_tile_imgs = set(await self._collect_tile_img_urls(page))
        existing_urls = set(await self._collect_video_urls(page))
        if exclude_urls:
            existing_urls |= set(exclude_urls)

        try:
            tiles = page.locator("img[src*='flow.google.com/asb']")
            cnt = await tiles.count()
            for i in range(min(cnt, 12)):
                if await tiles.nth(i).is_visible():
                    await tiles.nth(i).hover()
                    await asyncio.sleep(0.4)
                    existing_urls.update(await self._collect_video_urls(page))
        except Exception:
            pass
        return existing_urls, existing_tile_imgs
    async def _collect_video_urls(self, page) -> list[str]:
        return await page.evaluate(
            """() => {
                const urls = [];
                for (const v of document.querySelectorAll('video')) {
                    if (v.currentSrc) urls.push(v.currentSrc);
                    if (v.src) urls.push(v.src);
                    for (const s of v.querySelectorAll('source')) {
                        if (s.src) urls.push(s.src);
                    }
                }
                return [...new Set(urls.filter(Boolean))];
            }"""
        )

    def _validate_editor_url(self, url: str) -> None:
        """
        Verify the browser landed on an authenticated Google Flow editor route
        (e.g. flow.google.com/project/<id> or labs.google/fx/tools/flow),
        and reject marketing/login pages like flow.google.com/about.
        """
        from urllib.parse import urlparse

        parsed = urlparse((url or "").strip())
        host = (parsed.netloc or "").lower()
        path = (parsed.path or "").lower()

        if "accounts.google.com" in host:
            raise FlowPreSubmitError(
                "Google Flow redirected to Google Sign-In. Please authenticate the browser profile first."
            )
        if any(path.startswith(prefix) for prefix in FLOW_NON_EDITOR_PATH_PREFIXES):
            raise FlowPreSubmitError(
                f"Google Flow redirected to non-editor page '{url}'. Please sign in to access the Flow editor."
            )
        if not any(path.startswith(prefix) for prefix in FLOW_ALLOWED_EDITOR_PATH_PREFIXES):
            raise FlowPreSubmitError(
                f"Unverified Google Flow URL '{url}' is not a recognized editor route."
            )

    async def _check_auth_or_captcha(self, page) -> None:
        self._validate_editor_url(page.url or "")
        text = (await page.evaluate("() => document.body ? document.body.innerText.slice(0, 2000) : ''")) or ""
        low = text.lower()
        if any(tok in low for tok in ("verify you are human", "captcha", "recaptcha")):
            raise FlowPreSubmitError("CAPTCHA / human verification detected on Google Flow. Please solve it manually.")
        if "sign in" in low and ("labs.google" in (page.url or "").lower() or "flow.google.com" in (page.url or "").lower()):
            # Only raise if prompt box is not available
            prompt_box = await self._find_first_visible(page, PROMPT_SELECTORS, timeout_ms=1500)
            if prompt_box is None:
                raise FlowPreSubmitError("Google Flow login required. Please sign in to the automation browser profile.")

    async def _configure_low_credit_settings(self, page) -> None:
        """Select Video + Frames + 9:16 + 360p + 6 Sec + x1 inside the Settings popover and verify Video mode."""
        trigger = page.locator("button[aria-label='Settings trigger']").first
        if await trigger.count() == 0:
            raise FlowPreSubmitError("Google Flow Settings trigger not found; cannot verify Video mode.")

        await trigger.click()
        await asyncio.sleep(0.6)
        overlay = page.locator(".cdk-overlay-container").last
        for label in ("Video", "Frames", "9:16", "360p", "x1"):
            opt = overlay.locator(f"button:has-text('{label}')").first
            if await opt.count() > 0 and await opt.is_visible():
                await opt.click()
                await asyncio.sleep(0.25)

        # Set Length slider to 6 Sec (instead of default 8 Sec)
        slider = overlay.locator("input[type='range'], [role='slider']").first
        if await slider.count() > 0 and await slider.is_visible():
            try:
                cur_text = ((await overlay.inner_text()) or "").lower()
                if "6 sec" not in cur_text:
                    # Try direct range value update first, then arrow-key fallback
                    await slider.evaluate(
                        """(el) => {
                            if (el.tagName === 'INPUT') {
                                const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                                setter.call(el, '6');
                                el.dispatchEvent(new Event('input', { bubbles: true }));
                                el.dispatchEvent(new Event('change', { bubbles: true }));
                            }
                        }"""
                    )
                    await asyncio.sleep(0.25)
                    cur_text = ((await overlay.inner_text()) or "").lower()
                    if "6 sec" not in cur_text:
                        await slider.focus()
                        for _ in range(10):
                            cur_text = ((await overlay.inner_text()) or "").lower()
                            if "6 sec" in cur_text:
                                break
                            # If currently > 6 (e.g. 8 Sec), step left; else step right
                            if any(x in cur_text for x in ("7 sec", "8 sec", "9 sec", "10 sec")):
                                await page.keyboard.press("ArrowLeft")
                            else:
                                await page.keyboard.press("ArrowRight")
                            await asyncio.sleep(0.15)
            except Exception as exc:
                logger.warning("Could not adjust Flow length slider to 6 Sec: %s", exc)

        await page.keyboard.press("Escape")
        await asyncio.sleep(0.4)

        trigger_text = ((await trigger.inner_text()) or "").lower()
        if "video" not in trigger_text:
            raise FlowPreSubmitError(
                f"Google Flow is not in Video mode (Settings trigger shows: '{trigger_text.strip()}'). Aborting before submit."
            )

    async def _collect_overlay_img_srcs(self, overlay) -> list[str]:
        try:
            return await overlay.evaluate(
                """(root) => Array.from(root.querySelectorAll('img')).map(img => img.currentSrc || img.src || '').filter(Boolean)"""
            )
        except Exception:
            return []

    async def _find_attached_start_thumb(self, page):
        """Locate the attached Start frame thumbnail inside Google Flow's prompt bar."""
        candidates = [
            page.locator("flow-image-ingredient-chip img.chip-image").first,
            page.locator("button[aria-label='Image ingredient'] img").first,
            page.locator("button:has-text('Start') img").first,
            page.locator(
                "xpath=//button[contains(@aria-label, 'Swap')]/ancestor::div[position()<=3][1]//img"
            ).first,
            page.locator(
                "xpath=//div[@role='textbox' and @aria-label='What do you want to create?']"
                "/ancestor::div[position()<=4][1]//img"
            ).first,
            page.locator("form img, [contenteditable='true'] ~ div img").first,
        ]
        for loc in candidates:
            try:
                if await loc.count() > 0 and await loc.is_visible():
                    return loc
            except Exception:
                continue
        return None

    async def _attach_tile_via_animate(self, page, new_tile_src: str) -> bool:
        """Hover the newly uploaded tile in the grid, click 3-dots ('More options') -> 'Animate'."""
        tile_img = page.locator(f"img[src='{new_tile_src}']").first
        if await tile_img.count() == 0:
            return False

        # Allow Angular tile action overlay to finish mounting after upload
        await asyncio.sleep(0.8)

        more_selectors = (
            "button[aria-label='More options']",
            "button[aria-label*='More options' i]",
            "button[aria-label*='More actions' i]",
            "button:has(mat-icon:text('more_vert'))",
            "button:has-text('more_vert')",
        )
        animate_menu_sel = (
            ".cdk-overlay-pane [role='menuitem']:has-text('Animate'), "
            ".cdk-overlay-pane [role='menu'] button:has-text('Animate'), "
            ".cdk-overlay-pane button:has-text('Animate')"
        )

        for attempt in range(3):
            try:
                await tile_img.scroll_into_view_if_needed()
                await tile_img.hover()
                await asyncio.sleep(0.5 + attempt * 0.25)

                tile_card = tile_img.locator(
                    "xpath=ancestor::*[.//button[@aria-label='More options' "
                    "or contains(@aria-label, 'More options') "
                    "or contains(@aria-label, 'More actions') "
                    "or contains(@aria-label, 'Animate') "
                    "or contains(., 'more_vert')]][1]"
                ).first
                if await tile_card.count() > 0:
                    try:
                        await tile_card.hover()
                        await asyncio.sleep(0.35)
                    except Exception:
                        pass

                # 1) Direct 'Animate' icon button on the same tile (if exposed on hover)
                if await tile_card.count() > 0:
                    direct_animate = tile_card.locator(
                        "button[aria-label='Animate'], button[aria-label*='Animate' i]"
                    ).first
                    if await direct_animate.count() > 0:
                        try:
                            if await direct_animate.is_visible():
                                await direct_animate.click(timeout=5000)
                                await asyncio.sleep(0.9)
                                return True
                        except Exception:
                            pass

                # 2) Primary workflow: click 3-dot menu -> click 'Animate' across all overlays
                scope = tile_card if await tile_card.count() > 0 else page
                more_btn = None
                for sel in more_selectors:
                    cand = scope.locator(sel).first
                    if await cand.count() > 0:
                        more_btn = cand
                        break

                if more_btn is not None:
                    try:
                        await more_btn.click(timeout=5000)
                    except Exception:
                        await more_btn.click(force=True, timeout=5000)
                    await asyncio.sleep(0.55)
                    animate_item = page.locator(animate_menu_sel).first
                    if await animate_item.count() > 0 and await animate_item.is_visible():
                        await animate_item.click(timeout=5000)
                        await asyncio.sleep(0.9)
                        return True
                    await page.keyboard.press("Escape")
                    await asyncio.sleep(0.25)

                # 3) Fallback: right-click context menu on the exact uploaded tile
                try:
                    await tile_img.click(button="right", timeout=4000)
                    await asyncio.sleep(0.5)
                    animate_item = page.locator(animate_menu_sel).first
                    if await animate_item.count() > 0 and await animate_item.is_visible():
                        await animate_item.click(timeout=5000)
                        await asyncio.sleep(0.9)
                        return True
                    await page.keyboard.press("Escape")
                    await asyncio.sleep(0.25)
                except Exception:
                    pass
            except Exception as exc:
                logger.warning("Tile Animate attach attempt %d failed: %s", attempt + 1, exc)
                await asyncio.sleep(0.5)

        return False

    async def _upload_scene_image(self, page, img_file: Path) -> None:
        """
        Upload scene image to Google Flow and attach it to the prompt bar using:
        1) '+' Add media menu -> 'Upload' (native file chooser)
        2) Wait for the newly uploaded tile to appear in the 'Today' grid (unique flow.google.com/asb URL)
        3) Hover that tile -> click 3-dots ('More options') -> click 'Animate'
        4) Verify the Start frame chip mounted in the prompt bar + dHash match.
        """
        # 1. Clear any previously attached Start frame chip so stale image is never reused
        for clear_sel in (
            "flow-image-ingredient-chip button[aria-label='Image ingredient']",
            "button[aria-label*='Remove start' i]",
            "button[aria-label*='Clear start' i]",
            "button[aria-label*='Remove frame' i]",
            "button[aria-label*='Remove image' i]",
        ):
            clr = page.locator(clear_sel).first
            if await clr.count() > 0 and await clr.is_visible():
                await clr.click()
                await asyncio.sleep(0.4)

        # 2. Ensure any stale overlay is closed
        try:
            panes = page.locator(".cdk-overlay-pane")
            for _ in range(2):
                if await panes.count() > 0:
                    await page.keyboard.press("Escape")
                    await asyncio.sleep(0.25)
                else:
                    break
        except Exception:
            pass

        # 3. Primary workflow: '+' Add media menu -> Upload -> wait for new grid tile -> 3-dots -> Animate
        add_menu_btn = page.locator("button[aria-label='Add media menu']").first
        used_direct_upload = False
        new_tile_src = ""
        if await add_menu_btn.count() > 0 and await add_menu_btn.is_visible():
            try:
                raw_before = await self._collect_tile_img_urls(page)
                before_tile_srcs = set(raw_before) if isinstance(raw_before, list) else set()
            except Exception:
                before_tile_srcs = set()

            await add_menu_btn.click()
            await asyncio.sleep(0.5)
            menu_pane = page.locator(".cdk-overlay-pane").last
            upload_item = menu_pane.locator(
                "[role='menuitem']:has-text('Upload'), button:has-text('Upload')"
            ).first
            if await upload_item.count() > 0 and await upload_item.is_visible():
                try:
                    async with page.expect_file_chooser(timeout=10000) as fc_info:
                        await upload_item.click()
                    fc = await fc_info.value
                    await fc.set_files(str(img_file))
                    used_direct_upload = True
                except Exception as exc:
                    logger.warning("Direct Add media menu upload failed, falling back to Start picker: %s", exc)
                    try:
                        await page.keyboard.press("Escape")
                        await asyncio.sleep(0.2)
                    except Exception:
                        pass
            else:
                try:
                    await page.keyboard.press("Escape")
                    await asyncio.sleep(0.2)
                except Exception:
                    pass

        if used_direct_upload:
            for _ in range(50):
                await asyncio.sleep(0.5)
                try:
                    raw_cur = await self._collect_tile_img_urls(page)
                    cur_tile_srcs = raw_cur if isinstance(raw_cur, list) else []
                except Exception:
                    cur_tile_srcs = []
                added_tiles = [s for s in cur_tile_srcs if s not in before_tile_srcs]
                if added_tiles:
                    new_tile_src = added_tiles[0]
                    break

            if not new_tile_src:
                raise FlowPreSubmitError(
                    "Newly uploaded scene image did not appear in Google Flow media picker; "
                    "refusing to select an existing/stale thumbnail."
                )

            attached_ok = await self._attach_tile_via_animate(page, new_tile_src)
            if not attached_ok:
                raise FlowPreSubmitError(
                    "Uploaded image appeared in Google Flow grid, but clicking 3-dots -> 'Animate' failed."
                )
        else:
            # Fallback: Start frame modal ('Select a frame image')
            opened = False
            for opener_sel in (
                "button:has-text('Start')",
                "button[aria-label='Add ingredients to the prompt box']",
            ):
                loc = page.locator(opener_sel).first
                if await loc.count() > 0 and await loc.is_visible():
                    await loc.click()
                    await asyncio.sleep(0.8)
                    opened = True
                    break

            if not opened:
                raise FlowPreSubmitError(
                    "Google Flow image upload trigger not found; cannot upload required scene image."
                )

            overlay = page.locator(".cdk-overlay-pane:has-text('Select a frame image')").last
            if await overlay.count() == 0:
                overlay = page.locator(".cdk-overlay-pane").last
            if await overlay.count() == 0:
                overlay = page.locator(".cdk-overlay-container").last

            before_srcs = set(await self._collect_overlay_img_srcs(overlay))
            row_locator = overlay.locator(f"button:has-text('{img_file.name}')")
            before_row_count = await row_locator.count()

            file_input = overlay.locator(", ".join(FILE_INPUT_SELECTORS)).first
            if await file_input.count() > 0:
                await file_input.set_input_files(str(img_file))
            else:
                upload_btn = overlay.locator("button:has-text('Upload media')").first
                if await upload_btn.count() == 0:
                    raise FlowPreSubmitError(
                        "Google Flow 'Upload media' button not found inside Start frame picker; "
                        "cannot upload required scene image."
                    )
                async with page.expect_file_chooser(timeout=10000) as fc_info:
                    await upload_btn.click()
                fc = await fc_info.value
                await fc.set_files(str(img_file))

            new_src = ""
            new_row_appeared = False
            for _ in range(36):
                await asyncio.sleep(0.5)
                try:
                    if await row_locator.count() > before_row_count:
                        new_row_appeared = True
                        break
                except Exception:
                    pass
                cur_srcs = await self._collect_overlay_img_srcs(overlay)
                added = [s for s in cur_srcs if s not in before_srcs]
                if added:
                    new_src = added[0]
                    break

            if not new_row_appeared and not new_src:
                raise FlowPreSubmitError(
                    "Newly uploaded scene image did not appear in Google Flow media picker; "
                    "refusing to select an existing/stale thumbnail."
                )

            if new_row_appeared:
                new_row = row_locator.first
                if await new_row.is_visible():
                    await new_row.click()
                    await asyncio.sleep(0.8)
            elif new_src:
                new_thumb = overlay.locator(f"img[src='{new_src}']").first
                if await new_thumb.count() > 0 and await new_thumb.is_visible():
                    await new_thumb.click()
                    await asyncio.sleep(0.6)

            add_to_prompt = overlay.locator("button:has-text('Add to prompt')").first
            if await add_to_prompt.count() > 0 and await add_to_prompt.is_visible():
                for _ in range(6):
                    if await add_to_prompt.is_enabled():
                        break
                    await asyncio.sleep(0.3)
                await add_to_prompt.click()
                await asyncio.sleep(1.0)

        # Verify Start frame thumbnail mounted inside the prompt bar (poll up to 4s)
        attached_thumb = None
        for _ in range(8):
            attached_thumb = await self._find_attached_start_thumb(page)
            if attached_thumb is not None:
                break
            await asyncio.sleep(0.5)

        if attached_thumb is None:
            raise FlowPreSubmitError(
                "Uploaded image was not attached to Google Flow Start frame; aborting before Generate."
            )

        # Ensure the attached <img> finished loading before taking a dHash screenshot
        if hasattr(attached_thumb, "evaluate"):
            for _ in range(6):
                try:
                    loaded = await attached_thumb.evaluate(
                        "el => Boolean(el && el.complete && el.naturalWidth > 0)"
                    )
                    if loaded:
                        break
                except Exception:
                    break
                await asyncio.sleep(0.4)

        # 1) Exact asset URL match: if mounted chip uses the exact newly uploaded tile URL, skip flaky chip screenshot dHash
        attached_src = ""
        if hasattr(attached_thumb, "get_attribute"):
            try:
                attached_src = (await attached_thumb.get_attribute("src")) or ""
            except Exception:
                attached_src = ""

        def _flow_asset_key(u: str) -> str:
            if not u:
                return ""
            base = u.split("?")[0].strip()
            return base

        src_verified = False
        if new_tile_src and attached_src:
            k_new = _flow_asset_key(new_tile_src)
            k_att = _flow_asset_key(attached_src)
            if k_new and k_att and (k_new == k_att or k_new in attached_src or k_att in new_tile_src):
                src_verified = True

        # 2) Perceptual dHash fallback — prefer fetching raw image bytes (no CSS crop/overlay) over DOM screenshot
        if not src_verified:
            expected_dh = compute_dhash_from_file(img_file)
            expected_crop_dh = compute_dhash_from_file(img_file, center_crop_square=True)
            if expected_dh is not None and (attached_src or hasattr(attached_thumb, "screenshot")):
                try:
                    thumb_bytes = b""
                    if attached_src.startswith("http") and hasattr(page, "request"):
                        try:
                            resp = await page.request.get(attached_src, timeout=10000)
                            if resp.ok:
                                thumb_bytes = await resp.body()
                        except Exception:
                            thumb_bytes = b""
                    if not thumb_bytes and hasattr(attached_thumb, "screenshot"):
                        thumb_bytes = await attached_thumb.screenshot()
                    actual_dh = compute_dhash_from_bytes(thumb_bytes)
                    if actual_dh is not None:
                        dist_full = hamming_distance(expected_dh, actual_dh)
                        dist_crop = (
                            hamming_distance(expected_crop_dh, actual_dh)
                            if expected_crop_dh is not None
                            else dist_full
                        )
                        best_dist = min(dist_full, dist_crop)
                        if best_dist > 18:
                            raise FlowPreSubmitError(
                                "Attached Start frame thumbnail does not match scene image "
                                f"(dHash mismatch: full={dist_full}, crop={dist_crop}); aborting before Generate."
                            )
                except FlowPreSubmitError:
                    raise
                except Exception as exc:
                    logger.warning("Start thumbnail dHash verification skipped: %s", exc)

    async def generate_scene_video(
        self,
        page,
        prompt: str,
        image_path: str = "",
        timeout_seconds: int = 180,
        on_stage=None,
        project_url: str = "",
        exclude_urls: set[str] | None = None,
    ) -> FlowGenerationResult:
        """
        Submit a single scene to Google Flow and immediately capture the resulting video bytes.

        Pre-submit errors raise FlowPreSubmitError.
        Post-submit uncertainty raises FlowPostSubmitUncertainError.
        Post-generation download failures raise FlowDownloadError (preserving generated state).
        """
        try:
            target_url = (project_url or "").strip() or FLOW_URL
            await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(2.5)
            await self._check_auth_or_captcha(page)
            await self._configure_low_credit_settings(page)

            if image_path:
                img_file = Path(image_path)
                if not img_file.is_file():
                    raise FlowPreSubmitError(f"Input image not found at '{img_file}'.")
                await self._upload_scene_image(page, img_file)

            prompt_box = await self._find_first_visible(page, PROMPT_SELECTORS, timeout_ms=8000)
            if prompt_box is None:
                raise FlowPreSubmitError("Google Flow prompt input not found on page.")

            await prompt_box.click()
            await asyncio.sleep(0.2)
            try:
                await page.keyboard.press("Meta+A")
                await page.keyboard.press("Backspace")
                await page.keyboard.insert_text(prompt)
                await asyncio.sleep(0.3)
                entered_text = ((await prompt_box.inner_text()) or "").strip()
            except Exception:
                entered_text = ""

            if not entered_text:
                await prompt_box.fill(prompt)
                await asyncio.sleep(0.3)
                entered_text = ((await prompt_box.inner_text()) or "").strip()

            if not entered_text:
                raise FlowPreSubmitError(
                    "Failed to enter animation prompt into Google Flow ProseMirror textbox; aborting before Generate."
                )

            existing_urls, existing_tile_imgs = await self._snapshot_existing_videos(page, exclude_urls=exclude_urls)
            gen_btn = await self._find_first_visible(page, GENERATE_BUTTON_SELECTORS, timeout_ms=5000)
            if gen_btn is None:
                raise FlowPreSubmitError("Google Flow Generate button not found.")
            gen_enabled = False
            for _ in range(10):
                if await gen_btn.is_enabled():
                    gen_enabled = True
                    break
                await asyncio.sleep(0.3)
            if not gen_enabled:
                raise FlowPreSubmitError("Google Flow Generate button is disabled; prompt or image may be incomplete.")

            await gen_btn.click()
        except FlowPreSubmitError:
            raise
        except Exception as exc:
            raise FlowPreSubmitError(f"Pre-submit error on Google Flow: {exc}") from exc

        # --- POINT OF NO RETURN: submission_confirmed = True ---
        flow_project_url = str(page.url or FLOW_URL)
        deadline = asyncio.get_event_loop().time() + timeout_seconds
        if on_stage is not None:
            await on_stage("generating", flow_project_url, "", "")
        detected_url = ""
        url_type: Literal["https", "blob", "data", "unknown"] = "unknown"

        try:
            # Give Flow a brief window to start the new job before polling,
            # avoiding false positives from lazy-hydrated gallery videos.
            await asyncio.sleep(10.0)
            while asyncio.get_event_loop().time() < deadline:
                # Only hover NEW tile images that were NOT present before clicking Generate
                new_tile_imgs = []
                try:
                    current_tile_imgs = await self._collect_tile_img_urls(page)
                    new_tile_imgs = [u for u in current_tile_imgs if u not in existing_tile_imgs]
                    if new_tile_imgs:
                        new_tile = page.locator(f"img[src='{new_tile_imgs[0]}']").first
                        if await new_tile.count() > 0 and await new_tile.is_visible():
                            await new_tile.hover()
                            await asyncio.sleep(1.0)
                except Exception:
                    pass
                current_urls = await self._collect_video_urls(page)
                new_urls = [u for u in current_urls if u not in existing_urls]
                # Require either a brand-new tile image to have appeared or wait for Flow to mount the new output
                # so lazy-hydrated videos from previous projects in the same Flow board are never grabbed.
                if new_urls and (new_tile_imgs or len(existing_tile_imgs) == 0):
                    detected_url = new_urls[0]
                    url_type = classify_video_url(detected_url)
                    flow_project_url = str(page.url or flow_project_url)
                    if on_stage is not None:
                        await on_stage("generated", flow_project_url, detected_url, url_type)
                        await on_stage("downloading", flow_project_url, detected_url, url_type)
                    try:
                        raw, fmt = await extract_video_bytes_in_page(page, detected_url)
                    except Exception as dl_exc:
                        raise FlowDownloadError(
                            f"Video was generated ({url_type} URL) but download failed: {dl_exc}",
                            flow_project_url=flow_project_url,
                            generated_video_url=detected_url,
                            video_url_type=url_type,
                        ) from dl_exc
                    return FlowGenerationResult(
                        video_bytes=raw,
                        video_format=fmt,
                        generated_video_url=detected_url,
                        video_url_type=url_type,
                        flow_project_url=flow_project_url,
                        submission_confirmed=True,
                    )
                await asyncio.sleep(2.0)

            raise FlowPostSubmitUncertainError(
                f"Timed out after {timeout_seconds}s waiting for Google Flow video output.",
                flow_project_url=str(page.url or flow_project_url),
                generated_video_url=detected_url,
                video_url_type=url_type,
            )
        except (FlowPostSubmitUncertainError, FlowDownloadError):
            raise
        except Exception as exc:
            raise FlowPostSubmitUncertainError(
                f"Post-submit error after clicking Generate: {exc}",
                flow_project_url=str(page.url or flow_project_url),
                generated_video_url=detected_url,
                video_url_type=url_type,
            ) from exc

    async def recover_existing_video_only(
        self,
        page,
        flow_project_url: str = "",
        generated_video_url: str = "",
    ) -> FlowGenerationResult:
        """
        Download-only recovery: NEVER fills prompts and NEVER clicks Generate.

        Attempts to extract an already-generated video from:
        1. `generated_video_url` if it is a still-valid https:// URL.
        2. Navigating to `flow_project_url` and extracting the latest <video> or Download button.
        """
        if generated_video_url and classify_video_url(generated_video_url) == "https":
            try:
                raw, fmt = await extract_video_bytes_in_page(page, generated_video_url)
                return FlowGenerationResult(
                    video_bytes=raw,
                    video_format=fmt,
                    generated_video_url=generated_video_url,
                    video_url_type="https",
                    flow_project_url=flow_project_url,
                    submission_confirmed=True,
                )
            except Exception:
                pass

        target_url = flow_project_url or FLOW_URL
        await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(2.0)

        urls = await self._collect_video_urls(page)
        if not urls:
            raise RuntimeError(
                "No existing video found on Google Flow project page during download-only recovery "
                "(blob URLs from closed tabs cannot be recovered unless the project page re-hydrates a video element)."
            )

        latest_url = urls[0]
        raw, fmt = await extract_video_bytes_in_page(page, latest_url)
        return FlowGenerationResult(
            video_bytes=raw,
            video_format=fmt,
            generated_video_url=latest_url,
            video_url_type=classify_video_url(latest_url),
            flow_project_url=str(page.url or target_url),
            submission_confirmed=True,
        )

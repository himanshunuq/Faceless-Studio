"""Agent 7: Automate final cinematic video assembly via Claude.ai chat."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from pathlib import Path
import re
import subprocess
from typing import Any

from app.config import settings
from app.services.image_generation.browser_manager import BrowserManager
from app.services.video_generation.google_flow_client import validate_video_bytes

logger = logging.getLogger(__name__)

DEFAULT_CLAUDE_CHAT_URL = "https://claude.ai/chat/48931e01-6102-3a4c-8889-890211f0190c"


@dataclass
class ClaudeExportResult:
    output_file_path: str
    public_url: str
    file_size_bytes: int
    prompt_used: str
    claude_chat_url: str
    artifact_name: str
    verified_duration_seconds: float = 0.0
    verified_resolution: str = ""
    has_audio_stream: bool = False


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", (value or "video").strip().lower()).strip("_")
    return cleaned[:48] or "project_video"


def probe_video_file(file_path: Path) -> dict[str, Any]:
    """Extract duration, resolution, and audio presence using ffprobe."""
    meta: dict[str, Any] = {
        "verified_duration_seconds": 0.0,
        "verified_resolution": "",
        "has_audio_stream": False,
    }
    if not file_path.is_file():
        return meta
    try:
        proc = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type,width,height",
                "-of",
                "default=noprint_wrappers=1",
                str(file_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0:
            return meta
        width = ""
        height = ""
        for line in proc.stdout.splitlines():
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            if k == "duration":
                try:
                    meta["verified_duration_seconds"] = round(float(v), 2)
                except ValueError:
                    pass
            elif k == "codec_type" and v == "audio":
                meta["has_audio_stream"] = True
            elif k == "width" and v.isdigit():
                width = v
            elif k == "height" and v.isdigit():
                height = v
        if width and height:
            meta["verified_resolution"] = f"{width}x{height}"
    except Exception as exc:
        logger.warning("ffprobe failed for %s: %s", file_path, exc)
    return meta


def collect_project_clip_files(
    project_id: int,
    story_slug: str = "",
    scene_paths: list[str] | None = None,
) -> list[Path]:
    """
    Collect Agent 5 generated scene clips (scene_1.mp4 .. scene_N.mp4) plus manifest.json
    in strict numeric scene order. Checks story_slug folder first, then project_<id>, then
    explicit scene_paths from BulkVideoJob.
    """
    videos_root = (settings.media_root_path / "videos").resolve()
    candidate_dirs: list[Path] = []
    if (story_slug or "").strip():
        candidate_dirs.append((videos_root / story_slug.strip()).resolve())
    candidate_dirs.append((videos_root / f"project_{project_id}").resolve())

    # 1. Preferred: story_slug dir or project_<id> dir
    for vid_dir in candidate_dirs:
        if not vid_dir.is_dir():
            continue
        clips: list[tuple[int, Path]] = []
        for p in vid_dir.iterdir():
            if not p.is_file() or p.suffix.lower() not in (".mp4", ".webm", ".mov"):
                continue
            m = re.match(r"scene_(\d+)(?:_v\d+)?\.(mp4|webm|mov)$", p.name, re.IGNORECASE)
            if m:
                clips.append((int(m.group(1)), p))
        if clips:
            by_scene: dict[int, Path] = {}
            for num, p in sorted(clips, key=lambda pair: (pair[0], pair[1].stat().st_mtime)):
                by_scene[num] = p
            ordered = [by_scene[num] for num in sorted(by_scene.keys())]
            manifest = vid_dir / "manifest.json"
            if manifest.is_file():
                ordered.append(manifest)
            return ordered

    # 2. Fallback: explicit file paths from BulkVideoJob scenes_state_json
    if scene_paths:
        resolved_files: list[Path] = []
        seen: set[Path] = set()
        for raw in scene_paths:
            if not raw:
                continue
            p = Path(raw)
            if raw.startswith("/media/"):
                p = settings.media_root_path / raw[len("/media/") :]
            elif not p.is_absolute():
                p = settings.media_root_path / raw
            p = p.resolve()
            if p.is_file() and p not in seen:
                seen.add(p)
                resolved_files.append(p)
        if resolved_files:
            parent_manifest = resolved_files[0].parent / "manifest.json"
            if parent_manifest.is_file() and parent_manifest not in seen:
                resolved_files.append(parent_manifest)
            return resolved_files

    return []


def build_claude_editor_prompt(
    project_title: str,
    script_text: str,
    scenes: list[dict[str, Any]],
    clip_files: list[Path],
    language: str = "hi",
) -> str:
    """Build a production-level cinematic assembly prompt for Claude.ai."""
    video_clips = [p for p in clip_files if p.suffix.lower() in (".mp4", ".webm", ".mov")]
    total_target = sum(int(s.get("duration_seconds") or 6) for s in scenes) or len(video_clips) * 6
    out_name = f"{_slugify(project_title)}_final.mp4"

    timeline_lines: list[str] = []
    cursor = 0
    for idx, sc in enumerate(scenes, start=1):
        dur = int(sc.get("duration_seconds") or 6)
        phase = str(sc.get("story_phase") or "").strip()
        title = str(sc.get("title") or f"Scene {idx}").strip()
        line = str(sc.get("dialogue_hindi") or sc.get("narration_text") or "").strip()
        speaker = str(sc.get("speaker") or "narrator").strip()
        timeline_lines.append(
            f"- Scene {idx} ({cursor:02d}s–{cursor + dur:02d}s | {dur}s | {phase}): {title}\n"
            f"  Line ({speaker}): {line}"
        )
        cursor += dur

    clip_list = ", ".join(p.name for p in video_clips)
    lang_label = "Hindi" if (language or "").lower().startswith("hi") else (language or "Hindi")

    parts = [
        f"Edit these {len(video_clips)} uploaded clips ({clip_list}) plus manifest.json into a "
        f"high-quality, professional, production-ready vertical video for \"{project_title}\". "
        "Use the attached scene script to write the accompanying audio script, combine all the clips, "
        f"and provide a download link for the final video (`{out_name}`).",
        "",
        "### Audio & Voiceover Requirement (STRICT)",
        f"- The audio script **must be in natural {lang_label}** (clean, conversational, engaging storytelling).",
        "- Use a **natural, expressive human-sounding voiceover** — **not** a flat or robotic AI-generated voice. "
        "Match tone, emotion, and pacing accurately to each scene's duration below.",
        "- Mix gentle non-intrusive background music ducked under the voiceover, apply 50 ms micro-fades on cuts, "
        "and loudness-normalize the master to **-16 LUFS** (true peak -1.5 dB).",
        "",
        "### Editorial & Visual Requirements",
        f"1. **Exact Clip Order & Pacing:** Combine Scene 1 through Scene {len(video_clips)} in strict numeric order. "
        f"Trim any frozen leading/trailing frames cleanly so total runtime matches ~{total_target}s naturally.",
        "2. **Cinematic Flow:** Use clean, smooth cuts or ultra-brief dissolves (0.15–0.25s) only where they improve rhythm. "
        "Apply subtle, consistent warm color grading across every clip so lighting feels cohesive from start to finish.",
        "3. **Highest Output Quality:** Export vertical 9:16 at **1080×1920** (Lanczos upscale + subtle unsharp filter), "
        "30 fps, H.264 (`libx264`, `yuv420p`, CRF 18, `+faststart`), AAC 192 kbps stereo 48 kHz.",
        "4. **Clean Visuals:** No watermarks, no cluttered text overlays, keep the ending warm and crisp. "
        "Inspect every clip for accidental baked-in wrong text, numbers, percentages, or labels (e.g. '0% Humidity') and cleanly blur/mask them out before final export.",
        "5. **Narration Accuracy & No Duplicates:** Never repeat or speak an identical narration line across two scenes. "
        "Verify factual claims briefly (if a viral claim is unverified, frame it accurately as a popular claim) and keep each spoken line naturally paced inside its scene window.",
        "",
        "### Scene-by-Scene Timeline & Audio Guide",
        "\n".join(timeline_lines) if timeline_lines else f"- Combine all {len(video_clips)} clips sequentially.",
    ]

    if (script_text or "").strip():
        parts.extend(
            [
                "",
                "### Full Reference Script",
                script_text.strip(),
            ]
        )

    parts.extend(
        [
            "",
            f"### Deliverable",
            f"1. Build and render the final video `{out_name}` and expose it as a **downloadable MP4 output**.",
            "2. Include a brief QC summary listing final duration, resolution, audio loudness, and any clip continuity warnings you noticed.",
        ]
    )
    return "\n".join(parts)


class ClaudeEditorClient:
    """Automates uploading clips, sending the assembly prompt, and downloading the final MP4 from Claude.ai."""

    async def _list_mp4_output_labels(self, page) -> list[str]:
        return await page.evaluate(
            """() => {
                const labels = [];
                for (const btn of document.querySelectorAll('button, a')) {
                    const txt = (btn.innerText || '').trim();
                    const aria = (btn.getAttribute('aria-label') || '').trim();
                    if (/\\.mp4\\b/i.test(txt)) labels.push(txt.replace(/\\s+/g, ' '));
                    else if (/play video:\\s*[^\\s]+\\.mp4/i.test(aria)) labels.push(aria);
                }
                return [...new Set(labels)];
            }"""
        )

    async def _is_logged_in(self, page) -> bool:
        url = (page.url or "").lower()
        if "login" in url or "auth" in url:
            return False
        chat_input = page.locator("div[data-testid='chat-input'], [contenteditable='true'][role='textbox']").first
        return (await chat_input.count()) > 0

    async def _verify_logged_in(self, page, target_url: str = "", wait_seconds: int = 180) -> None:
        if await self._is_logged_in(page):
            return

        logger.warning(
            "Claude.ai is not logged in. Keeping Chrome open for up to %ds so you can sign in manually.",
            wait_seconds,
        )
        try:
            await page.bring_to_front()
        except Exception:
            pass

        deadline = asyncio.get_event_loop().time() + wait_seconds
        while asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(2.0)
            if page.is_closed():
                raise RuntimeError("Claude.ai login window was closed before sign-in completed.")
            if await self._is_logged_in(page):
                # Ensure we are on the requested chat URL after login completes
                cur_base = (page.url or "").split("?")[0]
                want_base = (target_url or "").split("?")[0]
                if want_base and want_base not in cur_base:
                    await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
                    await asyncio.sleep(2.0)
                return

        raise RuntimeError(
            "Claude.ai is still not logged in after waiting for manual sign-in. "
            "Sign in to Claude.ai in the automation Chrome window (~/chrome-flow-profile) and retry."
        )

    async def _download_output_mp4(
        self,
        page,
        target_dir: Path,
        project_title: str,
        preferred_label: str = "",
    ) -> tuple[Path, str]:
        """Open the target MP4 artifact in Claude's right panel and download it."""
        target_dir.mkdir(parents=True, exist_ok=True)
        artifact_btn = None
        if preferred_label:
            # Extract filename like foo_final.mp4
            m = re.search(r"([A-Za-z0-9_.\-]+\.mp4)", preferred_label, re.IGNORECASE)
            if m:
                fname = m.group(1)
                cand = page.locator(f"button:has-text('{fname}')").last
                if await cand.count() > 0 and await cand.is_visible():
                    artifact_btn = cand

        if artifact_btn is None:
            cand = page.locator("button:has-text('.mp4')").last
            if await cand.count() > 0 and await cand.is_visible():
                artifact_btn = cand

        if artifact_btn is None:
            raise RuntimeError("No downloadable .mp4 artifact found in Claude.ai Outputs panel.")

        artifact_name = ((await artifact_btn.inner_text()) or "").strip().splitlines()[-1].strip()
        if not artifact_name.lower().endswith(".mp4"):
            artifact_name = f"{_slugify(project_title)}_claude_final.mp4"

        await artifact_btn.click()
        await asyncio.sleep(1.5)

        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        safe_name = f"{_slugify(project_title)}_claude_{ts}.mp4"
        out_path = target_dir / safe_name

        # Strategy 1: Explicit Download button inside the artifact viewer
        dl_selectors = [
            "button[aria-label*='Download' i]",
            "a[download]",
            "button:has-text('Download')",
        ]
        for sel in dl_selectors:
            loc = page.locator(sel).last
            try:
                if await loc.count() > 0 and await loc.is_visible():
                    async with page.expect_download(timeout=30000) as dl_info:
                        await loc.click()
                    download = await dl_info.value
                    await download.save_as(str(out_path))
                    raw = out_path.read_bytes()
                    ok, _ = validate_video_bytes(raw)
                    if ok:
                        return out_path, artifact_name
            except Exception as exc:
                logger.warning("Claude Download selector '%s' attempt failed: %s", sel, exc)

        # Strategy 2: Extract mounted <video> src via in-page fetch
        video_src = await page.evaluate(
            """() => {
                const v = [...document.querySelectorAll('video')].reverse().find(el => el.currentSrc || el.src);
                return v ? (v.currentSrc || v.src) : '';
            }"""
        )
        if video_src:
            from app.services.video_generation.google_flow_client import extract_video_bytes_in_page

            raw, _ = await extract_video_bytes_in_page(page, video_src)
            out_path.write_bytes(raw)
            return out_path, artifact_name

        raise RuntimeError(
            "Found the MP4 artifact in Claude.ai, but could not trigger download automatically. "
            "Please click Download in the Claude Outputs panel."
        )

    async def assemble_and_download(
        self,
        *,
        project_id: int,
        project_title: str,
        script_text: str,
        scenes: list[dict[str, Any]],
        clip_files: list[Path],
        language: str = "hi",
        claude_chat_url: str = DEFAULT_CLAUDE_CHAT_URL,
        timeout_seconds: int = 360,
        download_existing_only: bool = False,
    ) -> ClaudeExportResult:
        target_url = (claude_chat_url or "").strip() or DEFAULT_CLAUDE_CHAT_URL
        prompt = build_claude_editor_prompt(
            project_title=project_title,
            script_text=script_text,
            scenes=scenes,
            clip_files=clip_files,
            language=language,
        )
        export_dir = (settings.media_root_path / "exports" / f"project_{project_id}").resolve()
        export_dir.mkdir(parents=True, exist_ok=True)

        # Fail fast BEFORE opening Claude.ai if there are no clips to upload
        if not download_existing_only and not clip_files:
            raise RuntimeError(
                f"No Agent 5 video clips found for project {project_id}. "
                "Generate scene clips first before running Claude Agent 7."
            )

        mgr = BrowserManager()
        session = await mgr.connect(fallback_to_profile=True)
        owns_page = False
        page = None
        try:
            page = next(
                (p for p in session.context.pages if target_url.split("?")[0] in (p.url or "")),
                None,
            )
            if page is None:
                if session.page and not session.page.is_closed():
                    page = session.page
                else:
                    page = await session.context.new_page()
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

            await self._verify_logged_in(page, target_url=target_url)

            if download_existing_only:
                out_path, artifact_name = await self._download_output_mp4(
                    page, export_dir, project_title
                )
            else:
                if not clip_files:
                    raise RuntimeError(
                        f"No video clips found for project {project_id} under media_storage/videos/project_{project_id}/."
                    )
                before_outputs = set(await self._list_mp4_output_labels(page))

                # 1. Upload all clips + manifest.json via Claude's multi-file upload input
                file_paths = [str(p) for p in clip_files]
                file_input = page.locator("input[data-testid='file-upload'], input[type='file']").first
                if await file_input.count() > 0:
                    await file_input.set_input_files(file_paths)
                else:
                    attach_btn = page.locator("button[data-testid='chat-input-attach']").first
                    if await attach_btn.count() == 0:
                        raise RuntimeError("Claude.ai file upload input not found.")
                    await attach_btn.click()
                    await asyncio.sleep(0.5)
                    upload_opt = page.locator("button:has-text('Upload'), [role='menuitem']:has-text('Upload')").first
                    async with page.expect_file_chooser(timeout=10000) as fc_info:
                        await upload_opt.click()
                    fc = await fc_info.value
                    await fc.set_files(file_paths)

                # Wait for attachment chips to appear AND finish uploading ("Uploading..." clears)
                first_stem = clip_files[0].stem
                attached_visible = False
                for _ in range(30):
                    await asyncio.sleep(1.0)
                    has_chip = await page.evaluate(
                        """(stem) => {
                            const txt = document.body ? document.body.innerText : '';
                            return txt.includes(stem);
                        }""",
                        first_stem,
                    )
                    if has_chip:
                        attached_visible = True
                        break
                if not attached_visible:
                    raise RuntimeError(
                        f"Clips were passed to Claude.ai uploader, but attachment '{first_stem}' did not appear in composer."
                    )

                for _ in range(90):
                    still_uploading = await page.evaluate(
                        """() => {
                            const txt = document.body ? document.body.innerText : '';
                            return txt.includes('Uploading...');
                        }"""
                    )
                    if not still_uploading:
                        break
                    await asyncio.sleep(1.0)
                await asyncio.sleep(1.0)

                # 2. Insert production-level prompt into tiptap ProseMirror input
                chat_input = page.locator("div[data-testid='chat-input']").first
                await chat_input.click()
                await asyncio.sleep(0.2)
                await page.keyboard.press("Meta+A")
                await page.keyboard.press("Backspace")
                await page.keyboard.insert_text(prompt)
                await asyncio.sleep(0.5)

                # 3. Wait for uploads to finish & press Enter to send (with Send button fallback)
                send_btn = page.locator("button[data-testid='chat-input-send']").first
                send_ready = False
                for _ in range(30):
                    if await send_btn.count() > 0 and await send_btn.is_enabled():
                        send_ready = True
                        break
                    await asyncio.sleep(1.0)
                if not send_ready:
                    raise RuntimeError("Claude.ai Send button stayed disabled (uploads may still be processing).")

                try:
                    await page.keyboard.press("Escape")
                    await asyncio.sleep(0.2)
                except Exception:
                    pass
                await chat_input.focus()
                await page.keyboard.press("Enter")
                await asyncio.sleep(1.0)
                # Fallback if Enter didn't submit (e.g. composer kept the draft text)
                still_has_text = ""
                try:
                    still_has_text = ((await chat_input.inner_text()) or "").strip()
                except Exception:
                    pass
                if still_has_text and await send_btn.count() > 0 and await send_btn.is_enabled():
                    await send_btn.click()

                # 4. Poll for a NEW downloadable .mp4 artifact in the Outputs panel
                deadline = asyncio.get_event_loop().time() + timeout_seconds
                new_label = ""
                await asyncio.sleep(10.0)
                while asyncio.get_event_loop().time() < deadline:
                    cur_outputs = await self._list_mp4_output_labels(page)
                    added = [lbl for lbl in cur_outputs if lbl not in before_outputs]
                    if added:
                        new_label = added[-1]
                        break
                    await asyncio.sleep(4.0)

                if not new_label:
                    raise RuntimeError(
                        f"Timed out after {timeout_seconds}s waiting for Claude.ai to produce a new .mp4 output. "
                        "Once Claude finishes, click 'Download Latest Claude Output' in the Dashboard."
                    )

                out_path, artifact_name = await self._download_output_mp4(
                    page, export_dir, project_title, preferred_label=new_label
                )

            rel_url = f"/media/{out_path.resolve().relative_to(settings.media_root_path.resolve()).as_posix()}"
            probe = probe_video_file(out_path)
            return ClaudeExportResult(
                output_file_path=rel_url,
                public_url=rel_url,
                file_size_bytes=out_path.stat().st_size if out_path.is_file() else 0,
                prompt_used=prompt,
                claude_chat_url=target_url,
                artifact_name=artifact_name,
                verified_duration_seconds=probe["verified_duration_seconds"],
                verified_resolution=probe["verified_resolution"],
                has_audio_stream=probe["has_audio_stream"],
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

from dataclasses import dataclass
import logging
import os
from pathlib import Path
import subprocess
from typing import Any, Literal

from app.config import settings

logger = logging.getLogger(__name__)


class BrowserConnectionError(RuntimeError):
    """Raised when Chrome cannot be connected via CDP or launched with a persistent profile."""


@dataclass
class BrowserSession:
    playwright: Any
    context: Any
    page: Any
    mode: str  # "cdp" | "persistent_profile"
    owns_browser: bool


_active_manual_session: BrowserSession | None = None


class BrowserManager:
    """Manages safe Playwright Chrome connections (CDP preferred, isolated persistent profile fallback)."""

    def __init__(
        self,
        cdp_url: str | None = None,
        executable_path: str | None = None,
        profile_dir: str | None = None,
        headless: bool | None = None,
    ) -> None:
        self.cdp_url = (cdp_url if cdp_url is not None else settings.chrome_cdp_url).strip()
        self.executable_path = (
            executable_path if executable_path is not None else settings.chrome_executable_path
        ).strip()
        raw_profile = profile_dir if profile_dir is not None else settings.chrome_profile_dir
        self.profile_dir = Path(os.path.expandvars(raw_profile)).expanduser().resolve()
        self.headless = settings.browser_headless if headless is None else headless

    def _is_pid_alive(self, pid: int) -> bool:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    def _has_active_chrome_process(self) -> bool:
        """Check whether any running Chrome process has this exact profile_dir in its args."""
        target = str(self.profile_dir)
        try:
            proc = subprocess.run(
                ["ps", "-axo", "pid,command"],
                capture_output=True,
                text=True,
                check=False,
            )
            for line in proc.stdout.splitlines():
                if target in line and ("Google Chrome" in line or "chrome" in line.lower()):
                    return True
        except Exception:
            pass
        return False

    def _extract_singleton_pid(self) -> int | None:
        singleton_lock = self.profile_dir / "SingletonLock"
        if not (singleton_lock.exists() or singleton_lock.is_symlink()):
            return None
        try:
            target = os.readlink(singleton_lock) if singleton_lock.is_symlink() else singleton_lock.read_text().strip()
            pid_part = target.rsplit("-", 1)[-1]
            return int(pid_part) if pid_part.isdigit() else None
        except Exception:
            return None

    def get_profile_lock_state(self) -> Literal["none", "stale", "active"]:
        """Distinguish between no lock, stale Singleton symlinks, and an active browser lock."""
        if _active_manual_session is not None:
            return "active"

        has_any_singleton = any(
            (self.profile_dir / name).exists() or (self.profile_dir / name).is_symlink()
            for name in ("SingletonLock", "SingletonSocket", "SingletonCookie")
        )
        if not has_any_singleton:
            return "active" if self._has_active_chrome_process() else "none"

        pid = self._extract_singleton_pid()
        if pid is not None and self._is_pid_alive(pid):
            return "active"
        if self._has_active_chrome_process():
            return "active"
        return "stale"

    def recover_stale_lock(self) -> bool:
        """Safely remove stale Singleton symlinks ONLY when no active process owns the profile."""
        if self.get_profile_lock_state() != "stale":
            return False
        removed = False
        for name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
            p = self.profile_dir / name
            if p.is_symlink() or p.exists():
                p.unlink()
                removed = True
        return removed

    def is_profile_locked(self) -> bool:
        """Return True only when an active browser/session owns the profile."""
        return self.get_profile_lock_state() == "active"

    async def connect(self, fallback_to_profile: bool = True) -> BrowserSession:
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise BrowserConnectionError(
                "Playwright is not installed. Run: pip install playwright"
            ) from exc

        pw = await async_playwright().start()

        # 1. Preferred: Explicit CDP endpoint
        if self.cdp_url:
            try:
                browser = await pw.chromium.connect_over_cdp(self.cdp_url, timeout=8000)
                context = browser.contexts[0] if browser.contexts else await browser.new_context()
                page = await context.new_page()
                return BrowserSession(
                    playwright=pw,
                    context=context,
                    page=page,
                    mode="cdp",
                    owns_browser=False,
                )
            except Exception as exc:
                if not fallback_to_profile:
                    await pw.stop()
                    raise BrowserConnectionError(
                        f"CDP connection refused at {self.cdp_url}: {exc}. "
                        "Launch Chrome with --remote-debugging-port=9222 --user-data-dir=\"$HOME/chrome-flow-profile\""
                    ) from exc
                logger.warning(
                    "CDP connection to %s failed (%s); falling back to persistent profile at '%s'",
                    self.cdp_url,
                    exc,
                    self.profile_dir,
                )

        # 2. Fallback: Dedicated isolated persistent Chrome automation profile
        lock_state = self.get_profile_lock_state()
        if lock_state == "active":
            await pw.stop()
            raise BrowserConnectionError(
                f"Automation Chrome profile at '{self.profile_dir}' is already open in another session. "
                "Close the manual login window (or call /api/browser/meta-ai/login-session/close) first."
            )
        if lock_state == "stale":
            self.recover_stale_lock()

        if not Path(self.executable_path).is_file():
            await pw.stop()
            raise BrowserConnectionError(
                f"Google Chrome executable not found at '{self.executable_path}'. "
                "Install Google Chrome or set CHROME_EXECUTABLE_PATH in .env."
            )

        self.profile_dir.mkdir(parents=True, exist_ok=True)
        try:
            context = await pw.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir),
                executable_path=self.executable_path,
                headless=self.headless,
                viewport={"width": 1280, "height": 840},
                args=[
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-blink-features=AutomationControlled",
                ],
            )
            page = await context.new_page()
            return BrowserSession(
                playwright=pw,
                context=context,
                page=page,
                mode="persistent_profile",
                owns_browser=True,
            )
        except Exception as exc:
            await pw.stop()
            raise BrowserConnectionError(
                f"Failed to launch Chrome persistent profile at '{self.profile_dir}': {exc}"
            ) from exc

    async def close(self, session: BrowserSession | None) -> None:
        if session is None:
            return
        try:
            if session.page and not session.page.is_closed():
                await session.page.close()
        except Exception:
            pass
        try:
            if session.owns_browser and session.context:
                await session.context.close()
        except Exception:
            pass
        try:
            if session.playwright:
                await session.playwright.stop()
        except Exception:
            pass


async def open_manual_login_session(target_url: str = "https://www.meta.ai/") -> dict[str, str | bool]:
    """Open the automation Chrome profile in visible headed mode for manual Meta AI login."""
    global _active_manual_session
    mgr = BrowserManager(headless=False)
    if mgr.is_profile_locked():
        raise BrowserConnectionError(
            f"Manual login session or Chrome process is already using '{mgr.profile_dir}'."
        )
    session = await mgr.connect(fallback_to_profile=True)
    _active_manual_session = session
    try:
        await session.page.goto(target_url, wait_until="domcontentloaded", timeout=25000)
    except Exception:
        # Keep window open even if initial load is slow so user can sign in
        pass
    return {
        "session_open": True,
        "browser_mode": session.mode,
        "profile_dir": str(mgr.profile_dir),
        "target_url": target_url,
        "message": "Visible Chrome opened with the automation profile. Please sign in to Meta AI manually, then close the session and run connection-test.",
    }


def get_manual_login_status() -> dict[str, str | bool]:
    mgr = BrowserManager(headless=False)
    return {
        "session_open": _active_manual_session is not None,
        "profile_locked": mgr.is_profile_locked(),
        "profile_dir": str(mgr.profile_dir),
    }


async def close_manual_login_session() -> dict[str, str | bool]:
    global _active_manual_session
    session = _active_manual_session
    _active_manual_session = None
    if session is not None:
        await BrowserManager().close(session)
    return {"session_open": False, "message": "Manual login browser session closed cleanly."}

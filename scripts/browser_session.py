"""
Isolated Persistent Browser Session Manager for Multi-Platform Data Recovery.
- Supports local Chrome / Edge fallback (no bundled Chromium download required if Chrome/Edge exists).
- Locks viewport to 1440x900 & device_scale_factor=1 to avoid Windows/macOS high-DPI coordinate drift.
- Keeps all sessions strictly local inside profiles/<profile_name> or a custom --profile-dir.
"""
import os
import re
from playwright.sync_api import sync_playwright

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PROFILES_ROOT = os.path.join(SKILL_ROOT, "profiles")


def sanitize_profile_name(name: str) -> str:
    safe = re.sub(r'[\\/:*?"<>|\s]+', "_", (name or "default").strip())
    return safe or "default"


def resolve_profile_dir(profile: str = "default", profile_dir: str | None = None) -> str:
    if profile_dir:
        path = os.path.abspath(os.path.expanduser(profile_dir))
    else:
        path = os.path.join(DEFAULT_PROFILES_ROOT, sanitize_profile_name(profile))
    os.makedirs(path, exist_ok=True)
    return path


class RecoveryBrowserSession:
    """Context manager launching a dedicated persistent browser context."""

    def __init__(
        self,
        profile: str = "default",
        profile_dir: str | None = None,
        channel: str = "chrome",
        headless: bool = False,
        background: bool = False,
        viewport: dict | None = None,
        locale: str = "zh-CN",
        timezone_id: str = "Asia/Shanghai",
    ):
        self.profile_dir = resolve_profile_dir(profile=profile, profile_dir=profile_dir)
        self.channel = channel
        self.headless = headless
        self.background = background
        self.viewport = viewport or {"width": 1440, "height": 900}
        self.locale = locale
        self.timezone_id = timezone_id
        self._pw = None
        self.context = None

    def _launch_with_fallback(self, args: list[str]):
        channels = [self.channel] if self.channel else []
        for fallback in ("chrome", "msedge", None):
            if fallback not in channels:
                channels.append(fallback)

        last_err = None
        for ch in channels:
            kwargs = dict(
                user_data_dir=self.profile_dir,
                headless=self.headless,
                viewport=self.viewport,
                device_scale_factor=1,
                locale=self.locale,
                timezone_id=self.timezone_id,
                args=args,
                ignore_default_args=["--enable-automation"],
            )
            if ch:
                kwargs["channel"] = ch
            try:
                return self._pw.chromium.launch_persistent_context(**kwargs)
            except Exception as exc:
                last_err = exc
        raise RuntimeError(
            f"Unable to launch Chrome/Edge/Chromium persistent context at {self.profile_dir}: {last_err}"
        )

    def __enter__(self):
        self._pw = sync_playwright().start()
        args = [
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if not self.headless and self.background:
            args.extend(
                [
                    "--start-minimized",
                    "--window-position=-32000,-32000",
                    "--window-size=1440,900",
                    "--disable-backgrounding-occluded-windows",
                    "--disable-renderer-backgrounding",
                    "--disable-background-timer-throttling",
                ]
            )
        elif not self.headless:
            args.extend(
                [
                    "--window-position=100,50",
                    "--window-size=1440,900",
                ]
            )

        self.context = self._launch_with_fallback(args)
        self.context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
        )
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.context:
            try:
                self.context.close()
            except Exception:
                pass
        if self._pw:
            try:
                self._pw.stop()
            except Exception:
                pass

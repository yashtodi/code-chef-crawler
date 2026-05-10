"""
Playwright browser management — Phase 2.
Uses a persistent Chrome profile to avoid bot detection.
"""
import asyncio
import random
import logging
from pathlib import Path
from playwright.async_api import async_playwright, Page, BrowserContext

from config import COURSE_URL, MIN_DELAY, MAX_DELAY

logger = logging.getLogger(__name__)

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

_LAUNCH_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-infobars",
    "--start-maximized",
]

# Injected before every page load to hide automation signals.
_STEALTH_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
Object.defineProperty(navigator, 'plugins',   {get: () => [1, 2, 3]});
Object.defineProperty(navigator, 'languages', {get: () => ['en-US', 'en']});
window.chrome = {runtime: {}};
"""

_LOGIN_SELECTORS = [
    "a[href*='/users/']",
    "[class*='user-name']",
    "[class*='userimg']",
    "[class*='avatar']",
    "img[alt*='profile']",
    "[class*='user-menu']",
    "[data-username]",
    "a[href*='/dashboard']",
    "a[href*='/profile']",
    "button[class*='user']",
]

_SESSION_COOKIE_KEYWORDS = ["session", "auth", "token", "user", "csrf", "remember"]

# Persistent profile lives next to this file so cookies survive across runs.
_PROFILE_DIR = str(Path(__file__).parent / "chrome_profile")


async def human_delay(min_d: float = MIN_DELAY, max_d: float = MAX_DELAY) -> None:
    await asyncio.sleep(random.uniform(min_d, max_d))


async def _apply_stealth(page: Page) -> None:
    await page.add_init_script(_STEALTH_SCRIPT)


async def _check_login(page: Page) -> bool:
    for selector in _LOGIN_SELECTORS:
        try:
            el = await page.query_selector(selector)
            if el:
                logger.debug("Login confirmed via selector: %s", selector)
                return True
        except Exception as exc:
            logger.debug("Selector '%s' raised: %s", selector, exc)

    try:
        cookies = await page.context.cookies()
        for c in cookies:
            if any(kw in c["name"].lower() for kw in _SESSION_COOKIE_KEYWORDS):
                logger.debug("Login inferred from cookie: %s", c["name"])
                return True
    except Exception as exc:
        logger.warning("Cookie check failed: %s", exc)

    return False


async def launch_browser():
    """
    Launch a persistent-profile browser context using real Chrome (falls back
    to bundled Chromium). Returns (page, context, playwright).

    Because a persistent context IS the browser object, callers should pass
    the returned context to close_browser() — not a separate browser handle.
    """
    pw = await async_playwright().start()

    # Try real Chrome first; fall back to bundled Chromium if not found.
    for channel in ("chrome", None):
        try:
            kwargs = dict(
                user_data_dir=_PROFILE_DIR,
                headless=False,
                slow_mo=50,
                args=_LAUNCH_ARGS,
                viewport={"width": 1366, "height": 768},
                user_agent=_USER_AGENT,
                ignore_default_args=["--enable-automation"],
            )
            if channel:
                kwargs["channel"] = channel

            context: BrowserContext = await pw.chromium.launch_persistent_context(**kwargs)
            label = "real Chrome" if channel else "bundled Chromium"
            print(f"[browser] Launched {label} with persistent profile.")
            break
        except Exception as exc:
            if channel:
                logger.warning("Real Chrome unavailable (%s), trying Chromium …", exc)
            else:
                raise

    page = await context.new_page()
    await _apply_stealth(page)

    print(f"[browser] Navigating to course URL …")
    await page.goto(COURSE_URL, wait_until="domcontentloaded", timeout=30_000)
    await human_delay()

    # If already logged in from a previous run, skip the prompt.
    if await _check_login(page):
        print("[browser] ✓ Existing session detected — skipping login prompt.\n")
        return page, context, pw

    print("\n" + "=" * 60)
    print("  Please log into CodeChef in the browser window.")
    print("  Once you are logged in, press Enter here to continue.")
    print("=" * 60 + "\n")

    loop = asyncio.get_event_loop()
    attempt = 0
    while True:
        attempt += 1
        await loop.run_in_executor(None, input, "  [waiting for Enter] ")
        print("[browser] Verifying login …")

        try:
            await page.goto(COURSE_URL, wait_until="domcontentloaded", timeout=30_000)
            await asyncio.sleep(2)
        except Exception as exc:
            logger.warning("Navigation back to course URL failed: %s", exc)

        if await _check_login(page):
            print("[browser] ✓ Login confirmed! Continuing …\n")
            break

        if attempt >= 3:
            print(f"[browser] WARNING: Could not detect login after {attempt} attempts. "
                  "Proceeding anyway.")
            break

        print("[browser] WARNING: No logged-in session detected.")
        print("          Make sure you are fully logged in, then press Enter again.\n")

    return page, context, pw


async def close_browser(context: BrowserContext, pw) -> None:
    try:
        await context.close()
    except Exception as exc:
        logger.warning("Error closing context: %s", exc)
    try:
        await pw.stop()
    except Exception as exc:
        logger.warning("Error stopping playwright: %s", exc)


# ---------------------------------------------------------------------------
# Smoke test:  python browser.py
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent))

    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%H:%M:%S",
    )

    async def smoke_test():
        print("\n=== Phase 2 Smoke Test ===")
        page, context, pw = await launch_browser()
        print(f"[smoke] Page title : {await page.title()}")
        print(f"[smoke] Current URL: {page.url}")
        print("[smoke] Phase 2 smoke test PASSED ✓")
        input("\n  Press Enter to close the browser … ")
        await close_browser(context, pw)

    asyncio.run(smoke_test())

"""
Course and lesson navigation / syllabus scraper — Phase 3.
Uses CodeChef's /api/learn/syllabus endpoint (no DOM scraping).
"""
import asyncio
import json
import logging
from pathlib import Path
from playwright.async_api import Page

from browser import human_delay
from config import COURSE_URL, SYLLABUS_FILE

logger = logging.getLogger(__name__)

_COURSE_SLUG = COURSE_URL.rstrip("/").split("/")[-1]
_API_URL     = f"https://www.codechef.com/api/learn/syllabus/{_COURSE_SLUG}?roadmapSlug="
_COURSE_BASE = f"https://www.codechef.com/learn/course/{_COURSE_SLUG}"
_RAW_JSON    = "syllabus_raw.json"


# ---------------------------------------------------------------------------
# Fetch
# ---------------------------------------------------------------------------

async def _fetch_syllabus(page: Page) -> dict:
    """
    Fetch the syllabus API using the browser's live session.
    Falls back to reading window.syllabusData populated by the page's own XHR.
    """
    # Strategy 1: direct fetch (fastest)
    try:
        data = await page.evaluate("""async (url) => {
            const r = await fetch(url, {
                credentials: 'include',
                headers: { 'Accept': 'application/json' }
            });
            if (!r.ok) throw new Error('HTTP ' + r.status);
            return await r.json();
        }""", _API_URL)
        if data:
            return data
    except Exception as exc:
        logger.warning("Direct API fetch failed: %s", exc)

    # Strategy 2: wait for the page's inline XHR to complete
    print("[crawler] Waiting for window.syllabusData …")
    deadline = asyncio.get_event_loop().time() + 15
    while asyncio.get_event_loop().time() < deadline:
        try:
            if not await page.evaluate("() => window.syllabusDataRequestPending"):
                data = await page.evaluate("() => window.syllabusData || null")
                if data:
                    return data
        except Exception:
            pass
        await asyncio.sleep(0.5)

    raise RuntimeError(
        f"Could not fetch syllabus from {_API_URL}\n"
        "Make sure you are logged in and the course slug is correct."
    )


# ---------------------------------------------------------------------------
# Parse
# ---------------------------------------------------------------------------
# Exact API structure observed in syllabus_raw.json:
#
#   data["modules"]          → list of module dicts
#     module["name"]         → module title  e.g. "Getting started with Python"
#     module["submodules"]   → list of submodule dicts
#       sub["name"]          → submodule title  e.g. "Output Operations"
#       sub["contest_code"]  → e.g. "ASKLPY2601"
#       sub["problems_with_status"] → list of lesson items
#         item["code"]        → e.g. "UNEDV01"
#         item["name"]        → lesson title
#         item["contentType"] → "default" = coding problem | "mcq" = reading/MCQ
# ---------------------------------------------------------------------------

def _parse_syllabus(data: dict) -> list[dict]:
    lessons: list[dict] = []

    for module in data.get("modules", []):
        module_title   = module.get("name", "Unknown Module")
        for sub in module.get("submodules", []):
            sub_title    = sub.get("name", "")
            contest_code = sub.get("contest_code", "")
            display_title = f"{module_title} › {sub_title}" if sub_title else module_title

            for item in sub.get("problems_with_status", []):
                code  = item.get("code", "")
                name  = (item.get("name") or code).strip()
                ctype = item.get("contentType", "default")

                # "default" = code editor / submission  |  "mcq" = reading/quiz
                lesson_type = "problem" if ctype == "default" else "reading"

                url = f"{_COURSE_BASE}/{contest_code}/problems/{code}"

                lessons.append({
                    "module_title":   display_title,
                    "lesson_title":   name,
                    "lesson_url":     url,
                    "type":           lesson_type,
                    "_code":          code,
                    "_contest":       contest_code,
                    "_content_type":  ctype,
                })

    return lessons


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

async def crawl_course(page: Page) -> list[dict]:
    """
    Fetch the full syllabus from CodeChef's API and return a flat lesson list.
    Saves syllabus_raw.json (raw API) and SYLLABUS_FILE (parsed list).
    """
    print(f"[crawler] Loading course page …")
    await page.goto(COURSE_URL, wait_until="domcontentloaded", timeout=30_000)
    await asyncio.sleep(2)

    print(f"[crawler] Fetching syllabus API …")
    data = await _fetch_syllabus(page)

    Path(_RAW_JSON).write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    syllabus = _parse_syllabus(data)

    if not syllabus:
        raise RuntimeError(
            f"Parser returned 0 lessons — inspect {_RAW_JSON} and update _parse_syllabus()."
        )

    Path(SYLLABUS_FILE).write_text(
        json.dumps(syllabus, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Summary
    modules   = {s["module_title"] for s in syllabus}
    n_problem = sum(1 for s in syllabus if s["type"] == "problem")
    n_reading = len(syllabus) - n_problem

    print(f"\n[crawler] Syllabus saved → {SYLLABUS_FILE}")
    print("\n" + "=" * 50)
    print(f"  Total modules  : {len(modules)}")
    print(f"  Total lessons  : {len(syllabus)}")
    print(f"  Problems       : {n_problem}")
    print(f"  Readings       : {n_reading}")
    print("=" * 50 + "\n")

    return syllabus


# ---------------------------------------------------------------------------
# Standalone test:  python crawler.py
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent))

    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%H:%M:%S",
    )

    async def test():
        from browser import launch_browser, close_browser
        page, context, pw = await launch_browser()

        syllabus = await crawl_course(page)

        print("First 10 syllabus entries:")
        print("-" * 90)
        for entry in syllabus[:10]:
            print(
                f"  [{entry['type']:7s}] "
                f"{entry['module_title'][:35]:<35} | "
                f"{entry['lesson_title'][:35]:<35} "
                f"({entry['_content_type']})"
            )
        print("-" * 90)

        await close_browser(context, pw)

    asyncio.run(test())

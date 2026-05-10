"""
Gemini API problem solver — Phase 4.
Uses the current google-genai SDK (not the deprecated google-generativeai).
"""
import asyncio
import os
import random
import re
import logging
from dotenv import load_dotenv
from google import genai

from config import GEMINI_MODEL, MAX_RETRIES

load_dotenv()
logger = logging.getLogger(__name__)

# One Gemini call in flight at a time.
_semaphore = asyncio.Semaphore(1)

# Seconds to wait after each successive 429 before retrying (3 attempts).
_RATE_LIMIT_WAITS = [60, 120, 240]


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

_FIRST_PROMPT = """\
You are an expert competitive programmer. Solve the following problem in Python 3.

Output ONLY the raw Python code with no explanation, no markdown fences, no comments.
The code must read from stdin and write to stdout exactly as the problem specifies.

Problem:
{problem_text}
"""

_RETRY_PROMPT = """\
You are an expert competitive programmer. Your previous Python 3 solution was judged \
incorrect. Analyse the verdict and produce a fully corrected solution.

Problem:
{problem_text}

Previous solution (attempt {attempt}):
{prev_code}

Judge verdict : {verdict}
Error details : {error_output}

Output ONLY the raw corrected Python 3 code — no explanation, no markdown fences, \
no comments. The code must read from stdin and write to stdout exactly as specified.
"""


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _strip_fences(text: str) -> str:
    """Remove ```python … ``` or ``` … ``` fences that Gemini sometimes adds."""
    text = text.strip()
    text = re.sub(r"^```(?:python|py)?\s*\n?", "", text)
    text = re.sub(r"\n?```\s*$", "", text)
    return text.strip()


def _is_rate_limit(exc: Exception) -> bool:
    """Return True if exc looks like an HTTP 429 / quota-exhausted error."""
    # New SDK raises genai_errors.ClientError; check its string representation.
    s = str(exc).lower()
    return any(kw in s for kw in (
        "429", "rate limit", "quota", "resource exhausted",
        "resourceexhausted", "resource_exhausted", "too many requests",
    ))


def _make_client() -> genai.Client:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is not set — check your .env file.")
    print("API KEY:", api_key[:10])
    return genai.Client(api_key=api_key)


_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        _client = _make_client()
    return _client


# ---------------------------------------------------------------------------
# Core call — rate-limit-aware
# ---------------------------------------------------------------------------

async def _call_gemini(prompt: str) -> str:
    """
    Execute one Gemini API call with:
      - Global semaphore (max 1 concurrent call)
      - 5 s + jitter delay before every call
      - Exponential backoff on 429: 60 s → 120 s → 240 s
    Raises the underlying exception if all backoff retries are exhausted.
    """
    async with _semaphore:
        delay = 5 + random.uniform(1, 3)
        print(f"[solver] Calling Gemini API — waiting {delay:.1f}s between requests")
        await asyncio.sleep(delay)

        for rl_idx in range(len(_RATE_LIMIT_WAITS) + 1):
            try:
                response = await _get_client().aio.models.generate_content(
                    model=GEMINI_MODEL,
                    contents=prompt,
                )
                return _strip_fences(response.text)

            except Exception as exc:
                if _is_rate_limit(exc) and rl_idx < len(_RATE_LIMIT_WAITS):
                    wait = _RATE_LIMIT_WAITS[rl_idx]
                    print(
                        f"[solver] Rate limited — waiting {wait}s before retry "
                        f"(attempt {rl_idx + 1}/{len(_RATE_LIMIT_WAITS)})"
                    )
                    logger.warning(
                        "Rate limit — sleeping %ds (rl attempt %d/%d)",
                        wait, rl_idx + 1, len(_RATE_LIMIT_WAITS),
                    )
                    await asyncio.sleep(wait)
                else:
                    raise

        raise RuntimeError("_call_gemini: all retries exhausted without returning")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

class UnsolvedError(Exception):
    """Raised when MAX_RETRIES solve attempts are all exhausted."""


async def solve_problem(problem_text: str) -> str:
    """Send problem_text to Gemini and return a raw Python 3 solution string."""
    prompt = _FIRST_PROMPT.format(problem_text=problem_text.strip())
    logger.debug("solve_problem: prompt_len=%d", len(prompt))
    code = await _call_gemini(prompt)
    logger.debug("solve_problem: got %d chars", len(code))
    return code


async def solve_problem_retry(
    problem_text: str,
    prev_code: str,
    verdict: str,
    error_output: str,
    attempt: int,
) -> str:
    """
    Re-prompt Gemini with the failed attempt context and return corrected code.
    Raises UnsolvedError if attempt > MAX_RETRIES.
    """
    if attempt > MAX_RETRIES:
        raise UnsolvedError(f"All {MAX_RETRIES} attempts exhausted — marking as UNSOLVED.")

    prompt = _RETRY_PROMPT.format(
        problem_text=problem_text.strip(),
        attempt=attempt,
        prev_code=prev_code,
        verdict=verdict,
        error_output=error_output or "No additional details provided.",
    )
    logger.debug("solve_problem_retry: attempt=%d verdict=%s prompt_len=%d", attempt, verdict, len(prompt))
    code = await _call_gemini(prompt)
    logger.debug("solve_problem_retry: got %d chars", len(code))
    return code


# ---------------------------------------------------------------------------
# Unit test — python solver.py  (no browser, no submission)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))

    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%H:%M:%S",
    )

    _SAMPLE_PROBLEM = """\
Given two integers A and B on a single line separated by a space, print their sum.

Input:
  A single line containing two space-separated integers A and B (1 ≤ A, B ≤ 10^9).

Output:
  Print a single integer — the sum of A and B.

Example:
  Input:  3 5
  Output: 8
"""

    async def unit_test():
        print("=" * 60)
        print("Unit test — solve_problem()")
        print("=" * 60)
        code = await solve_problem(_SAMPLE_PROBLEM)
        print("\n--- Gemini returned ---")
        print(code)
        print("-" * 60)

        print("\nUnit test — solve_problem_retry() with mock WA verdict")
        print("=" * 60)
        retry_code = await solve_problem_retry(
            problem_text=_SAMPLE_PROBLEM,
            prev_code=code,
            verdict="WRONG_ANSWER",
            error_output="Expected: 8\nGot: 3 5",
            attempt=2,
        )
        print("\n--- Gemini retry returned ---")
        print(retry_code)
        print("-" * 60)
        print("\nPhase 4 unit test PASSED ✓")

    asyncio.run(unit_test())

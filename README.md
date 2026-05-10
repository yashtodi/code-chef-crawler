Attempted to build an automated CodeChef course solver using Playwright 
for browser automation and the Gemini API for solving problems.

What works:
- Playwright browser launch with stealth and persistent session
- Manual login handoff flow
- Course crawler (partial)

What doesn't work:
- Gemini API integration in solver.py hits rate limits and quota 
  errors on the free tier — needs proper throttling or a paid key
- Full end-to-end run never completed

Known issues:
- google.generativeai package deprecated, migrating to google.genai
- Free tier Gemini quota (1500 req/day) too low for sustained use
- Submitter and orchestrator untested

Next steps:
- Fix rate limiting in solver.py with exponential backoff

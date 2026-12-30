# Options Swing Scanner

Analysis-only Python project (Windows, PyCharm). Run from the repo root with `.\.venv\Scripts\python.exe`. Prioritize data integrity.

## Boundaries
- No position sizing, account-size logic, portfolio allocation, contract-count recommendations or trade execution.
- Never print, expose, commit or modify secrets in `.env`.
- Require explicit user instructions to change scoring, replace working API integrations or undertake major refactors.

## Scanner rules
- Run after market close. Align daily sessions with SPY. Exclude stale volume from scoring.
- Keep stale or malformed news out of Claude. Alpaca indicative quotes are for screening only.
- Prefer deterministic Python. Preserve Python-owned production scores where implemented. Claude may interpret results.

## Workflow
- Inspect relevant paths and name files to change before editing. Keep changes small and isolated. Preserve unrelated behavior and avoid unrelated refactors.
- Syntax-check modified Python files, then run the narrowest relevant standalone test first. Run the full scanner only when necessary.
- Report exact changes, verification and any regressions.

See [README.md](README.md) for setup and [ROADMAP.md](ROADMAP.md) for modules, milestones and validation plans as needed.

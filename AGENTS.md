# Project: Options Swing Scanner

## Purpose
Python scanner for identifying options swing-trade candidates using:
- Alpaca market data
- technical analysis
- news/catalyst analysis
- Claude catalyst analysis
- option-chain analysis
- earnings risk
- higher-timeframe volume profile

## Environment
- Windows
- PyCharm
- Python virtual environment: .venv
- Run commands from the repository root.

## Safety / Scope
- Do not add position sizing, account-size logic, portfolio allocation,
  contract-count recommendations, or automated trade execution.
- This project is analysis-only.
- Never print, expose, commit, or modify secrets in `.env`.
- Do not replace working API integrations without explicit instruction.
- Do not change scoring logic unless specifically requested.

## Coding workflow
- Make small, isolated changes.
- Before editing, inspect the relevant code paths.
- Explain which files will change.
- Preserve existing behavior unless the task requires otherwise.
- Prefer deterministic Python logic over LLM judgment where possible.
- Do not silently refactor unrelated code.

## Verification
After changes:
1. Run syntax checks on modified Python files.
2. Run the narrowest relevant standalone test first.
3. Only run the full scanner when necessary.
4. Report exactly what changed and what was verified.
5. Flag regressions instead of hiding them.

## Important project behavior
- Scanner is intended to run after market close.
- Daily stock sessions must align with SPY.
- Stale volume data must not affect scoring.
- Stale or malformed news must not reach Claude.
- Alpaca indicative option quotes are screening data, not executable prices.
- Claude may provide interpretation, but deterministic Python owns production scores where implemented.

## Files
- scanner.py: main pipeline
- technicals.py: technical scoring and trade levels
- market_data.py: Alpaca daily bars
- catalysts.py: news retrieval and filtering
- claude_ranker.py: catalyst analysis
- options_chain.py: option-chain retrieval/filtering/scoring
- volume_profile.py: volume-profile construction
- claude_volume.py: Claude volume interpretation
- claude_usage.py: Claude token accounting

## Current development priority
Data-integrity work is in progress.
Do not jump ahead to major refactors unless explicitly asked.
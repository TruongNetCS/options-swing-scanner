# Options Swing Scanner

Analysis-only Python scanner combining technical setups, news/catalysts, option-chain screening, earnings risk, higher-timeframe volume profiles, and market regime. It does not size positions, allocate capital, recommend contract counts, or execute trades.

## Setup (Windows / PowerShell)

Run commands from this repository's root. The development environment uses Python 3.13.9.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The dependency file pins the installed direct dependencies; it is not a complete transitive lockfile. Reuse an existing `.venv` rather than recreating it unnecessarily.

Configure API credentials locally in the ignored `.env` file: `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `MASSIVE_API_KEY`, `ANTHROPIC_API_KEY`, and `ALPHA_VANTAGE_API_KEY`. Never commit credentials. Alpaca data access must cover the feeds used by the project, including SIP volume data. Claude calls can incur API charges.

## Run and test

Run after market close, using completed daily sessions:

```powershell
.\.venv\Scripts\python.exe scanner.py
```

Each run writes `scan_output.txt` and `trade_report.txt`, updates validation history, and may update API caches. Importing `scanner` no longer starts a scan or truncates reports; API modules still initialize their configured clients. Logging/report-write failures are displayed without ending analysis. Existing unreadable validation history is preserved; warnings mean history was not safely updated and needs investigation.

Run unit tests without starting a live scan:

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
```

## Code map

- `scanner.py`: explicit entry point and analysis pipeline.
- `reporting.py`: entry lifecycle, actionability, and candidate classification.
- `trade_report.py` / `scan_logging.py`: report rendering and optional console-file capture.
- `market_regime.py`: deterministic SPY/QQQ/IWM context, with a bounded trade-quality adjustment; unusable benchmark data produces no adjustment.
- `historical_replay.py`: saved plan history, lifecycle reconciliation, and underlying-price replay.
- `AGENTS.md`: project constraints and workflow.
- `ROADMAP.md`: module reference, implementation checklist and development priorities.

## Replay assumptions

Replay excludes the signal-day bar and uses subsequent daily-bar overlap with the saved entry range. The saved entry reference is the assumed fill, not evidence of an executable fill. Stop/target collisions within the same daily bar remain stop-first. An opening gap through an existing stop uses the adverse opening price, so losses may exceed 1R; target gaps are capped at the planned target. T1 and T2 are evaluated independently.

Incomplete observation windows remain `WAITING` or `OPEN`. Open outcomes are excluded from completed-outcome statistics. Replay measures underlying-price results in R, not option-contract P&L, and does not model slippage beyond the stop-gap assumption. Alpaca indicative option quotes are screening data, not executable prices.

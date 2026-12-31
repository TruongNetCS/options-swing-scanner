# ![Options Swing Scanner — Quantitative Options Analysis and AI-Assisted Market Research](docs/images/project-banner.png)

![Development preview v0.4.1](https://img.shields.io/badge/development_preview-v0.4.1-16324F?style=flat-square)
![Python 3.13](https://img.shields.io/badge/Python-3.13-326998?style=flat-square)
![Analysis only](https://img.shields.io/badge/scope-analysis_only-087F6A?style=flat-square)

An end-of-day Python scanner that ranks options swing setups and explains what still needs confirmation. It screens a 15-stock watchlist against completed market sessions, checks available contracts, and produces a short report for the next review.

## Work in progress

- **v0.4.1 is a development preview.** It documents the project’s progress and demonstrates the scanner’s current capabilities. This release is incomplete and is not ready for production use.
- Scoring rules, data checks, and report formats may change. Predictive performance remains unverified. Treat sample scans as demonstrations only and do not rely on them for trading decisions.

[Sample scan](#sample-scan) · [Scoring](#how-ranking-works) · [Run locally](#run-locally) · [Validation](#validation-and-limits) · [Roadmap](ROADMAP.md)

## Sample scan

**December 29, 2026 market session** · 15 stocks screened · 2 on watch · 0 requiring an immediate recheck

- **#1 AMZN - 91.7 (A+)** · Bullish breakout · Waiting for breakout. Historical volume covers only part of the target path.
- **#2 TSLA - 87.7 (A)** · Bullish pullback · Waiting for support retest. A volume barrier lies on the path to the second target.

**Why was an A+ setup still on watch?** AMZN closed at $273.99, below its $275.89–$277.05 entry range. Its score ranked the setup first. The closing price kept it on watch. Both selected contracts also extended past the reported earnings dates.

This condensed historical example illustrates how to read the report. The scanner requires fresh confirmation when a setup reaches its entry range.

## How a scan works

```mermaid
flowchart TD
    A["Watchlist and benchmarks"] --> B["Verify completed daily bars against SPY"]
    B --> C["Screen technical setups"]
    C --> D["Check option quotes and liquidity"]
    D --> E["Filter news and assess catalysts"]
    E --> F["Check earnings and build volume profiles"]
    F --> G["Rank setups and evaluate entry status"]
    G --> H["Watchlist and diagnostics"]
    G --> I["Save plans for historical replay"]
```

- **Market data** - The official trading calendar, completed sessions, and alignment with SPY. QQQ and IWM add broader market context.
- **Technical screening** - Trend, price structure, RSI, ATR, moving averages, relative volume, and relative strength. A technical score of 75 or higher advances to deeper review.
- **Option screening** - Contract direction, days to expiration, delta, bid/ask spread, open interest, and available daily volume. Invalid or mismatched quotes are rejected.
- **Catalysts** - Company relevance, duplicate stories, and publication times. Claude receives eligible news only after the scanner finds a viable contract.
- **Earnings and volume** - Whether a contract spans earnings and how the entry, stop, and targets relate to 20-, 60-, and 120-session volume profiles.

### How ranking works

Python combines three components for setups with a qualifying contract.

- **Stock setup** - 60% · Technical score after the catalyst adjustment
- **Option quality** - 25% · Quality of the highest-ranked eligible contract
- **Risk quality** - 15% · Distance from the underlying entry reference to the stop

The scanner then applies an earnings penalty, a volume adjustment, and a bounded market-regime adjustment. The final score ranges from 0 to 100. **A score of 90 does not imply a 90% probability of success.**

Claude interprets filtered news and volume structure. Python validates the inputs, calculates price relationships, and applies the scoring rules. The report shows each setup’s rank, entry status, and data warnings separately.

### What happens when data is incomplete?

- **Wrong quote session** — The scanner quarantines the quotes. A setup with no usable contract receives no final trade-quality score.
- **Missing daily option volume** — The scanner uses the remaining liquidity metrics and discloses the normalized score.
- **Unconfirmed earnings** — The setup stays out of the qualified list until the calendar can be verified.
- **Partial target coverage** — The report flags uncertainty beyond the observed price range. This warning does not change the score.

## Run locally

The development environment uses Windows, PowerShell, and Python 3.13.9. Run commands from the repository root.

### 1. Install dependencies

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Reuse an existing virtual environment if available. [requirements.txt](requirements.txt) pins direct dependencies.

### 2. Configure data providers

Create a local `.env` file in the repository root. Keep credentials out of Git, reports, and screenshots.

- **Alpaca** - `ALPACA_API_KEY`, `ALPACA_SECRET_KEY` · Calendar, stock bars, option chains, and liquidity
- **Massive** - `MASSIVE_API_KEY` · Company news
- **Alpha Vantage** - `ALPHA_VANTAGE_API_KEY` · Earnings calendar
- **Anthropic** - `ANTHROPIC_API_KEY` · Claude interpretation

**Cost controls** — Live scans can incur API charges. In [config.py](config.py), `CLAUDE_MAX_CALLS` limits new Claude requests per scan. Set it to `0` to allow cached interpretations only. `CLAUDE_TOKEN_THRESHOLD` is checked between responses, so the last response can exceed it. Both default to `None`.

### 3. Run after the market closes

Allow at least 20 minutes after the official close, including on shortened sessions. The scanner uses delayed historical data and indicative option quotes on Alpaca Basic.

```powershell
.\.venv\Scripts\python.exe scanner.py
```

- `trade_report.txt` - Review ranked setups, entry ranges, selected contracts, and risks
- `diagnostic_report.txt` - Trace score components, data exclusions, target coverage, and history warnings
- `scan_output.txt` - Inspect runtime, API requests, cache reuse, and Claude usage
- `validation_signals.json` - Track saved plans and subsequent observations across scans

Live runs can update local caches and validation history. The scanner has no order execution, account sizing, or portfolio allocation functionality.

## Validation and limits

**184 automated tests passed at the v0.4.1 checkpoint.** They cover software behavior, including session alignment, quote rejection, cache recovery, and scoring consistency. Predictive performance remains under evaluation.

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
```

<details>
<summary>How historical replay measures outcomes</summary>

Replay tracks the underlying stock in units of initial risk (R). One R is the distance between the entry reference and the stop. Replay assumes a fill at the saved entry reference when an eligible daily bar first overlaps the entry range.

If a daily bar reaches both a stop and a target, replay assumes the stop occurred first. Gaps through an existing stop can produce losses greater than 1R. Favorable gaps are capped at the planned target. The two targets are evaluated independently, and unresolved observations stay out of completed-outcome statistics.

These results do not model option premiums, executable fills, or contract profit and loss. Indicative quotes are for screening only.

</details>

## Development roadmap

- **v0.4.1 · Development preview** - Fixed watchlist, data-integrity checks, batched requests, incremental caching, and usage controls
- **Next · Dynamic universe** - Pilot 50 symbols and compare the expanded list with the original 15 on identical inputs
- **Production freeze** - Version scoring rules and reproduce rankings from saved inputs
- **Forward validation** - Compare outcomes against a technical-only baseline on the same setups

See the [full roadmap](ROADMAP.md) for implementation details and validation criteria.

---

This project is for research and software development. Its rankings are screening results and provide no assurance of future returns.

# Options Swing Scanner roadmap

**Current milestone — [v0.4.1 Development Preview](CHANGELOG.md)**

The scanner runs on a fixed watchlist of 15 stocks. The next milestone is a controlled pilot of 50 dynamically selected symbols. The original watchlist will remain available for comparison.

## Progress

- **Implemented** — Phases 1–3 cover credential handling, replay history, entry commentary, and data integrity.
- **Verification ongoing** — Phase 4 covers volume calculations and target coverage. Remaining checks can run alongside expansion.
- **Implemented and tested** — Phase 4.1 covers batching, caching, request pacing, and cost controls. Live verification across trading sessions remains open.
- **Next** — [Phase 4.2](#42-expand-the-stock-universe) adds stock discovery and configurable eligibility filters.
- **Planned** — Phases 5 and 6 freeze the scoring rules and evaluate predictive performance.

Checked items describe implemented behavior. Unchecked items identify work or verification still outstanding. The [implementation checklist](#implementation-checklist) groups features by subsystem.

## 1. Protect credentials and validation history

- [x] Return safe earnings error codes and HTTP status. Test that a provider failure containing a dummy key cannot expose it in scanner output.
- [x] Preserve completed plans when the 120-bar window advances. Flag unresolved plans with insufficient history.
- [x] Keep the first observation time and original scores when a plan ID recurs.
- [x] Use the scan time and exchange calendar to find the first eligible full session. Exclude earlier bars from replay.
- [ ] Review flagged legacy observations before using them for performance comparisons. Back up local history before any migration.

## 2. Make Python authoritative for entry facts

- [x] Derive price, range, distance, and trigger status in Python. Use the same entry facts for fresh and cached interpretations.
- [x] Limit Claude’s volume interpretation to structure and risk. Validate cached responses against the expected schema.
- [x] Test above-range, below-range, and exact-boundary cases for bullish and bearish plans.
- [x] Compute volume metrics before requesting interpretation. Retain diagnostic results when interpretation fails.
- [ ] Test report, console, and saved-plan agreement during a simulated Claude outage. Compare fallback adjustments before proposing any production scoring change.

Reference cases from the December 28, 2026 close

- **AMZN** — $274.04 was $1.86 below the $275.90–$277.12 range. The correct status was waiting for a breakout.
- **TSLA** — $385.83 was $5.05 above the $377.68–$380.78 range. The correct status was waiting for a support retest.

## 3. Strengthen checks before ranking

- [x] **Options** — Reject crossed, nonpositive, and nonfinite prices. A $2.10 bid against a $2.00 ask must fail while a valid neighboring contract survives.
- [x] **Earnings** — Keep stale, unavailable, and unconfirmed calendars out of final candidates. Use fiscal periods to distinguish a new quarter from a revised date.
- [x] **News** — Check full timezone-aware timestamps before selection and deduplication. Distinguish provider failure from an empty result and skip Claude when evidence is insufficient.
- [x] **Daily data** — Verify SPY against the latest completed calendar session. A downstream technical calculation failure prevents an overall integrity pass.
- [x] **Liquidity** — Disclose missing daily option volume, the scoring components used, and any normalization.

## 4. Verify volume profiles and target coverage

- [x] Check all expected regular-session bars through the official close, including early closes. Refresh incomplete caches regardless of age and quarantine profiles that remain incomplete.
- [x] Correct the upper bin boundary. With $1 bins, all volume from $100.00–$100.20 belongs in the $100–$101 bin. Test exact boundaries, flat bars, and conservation of total volume.
- [x] Keep target-path warnings separate from production scoring.
- [ ] Verify that each 20-, 60-, and 120-session profile has sufficient distinct sessions. A single day must never produce three-timeframe confluence.
- [ ] Replay identical saved inputs through the old and corrected bin calculations. Compare profile levels, entry ranges, scores, and rankings.
- [ ] Display uncovered percentages explicitly. In the December 28 AMZN example, 504 sessions covered only 42.5% of the first target path and 25.5% of the second.

## 4.1. Prepare for larger scans

- [x] Batch and paginate Alpaca daily bars. Cache by symbol and session, update incrementally, and respect the 20-minute delay after the official close.
- [x] Pace Alpaca requests at 180 per minute by default. Test throttling, retries, missing pages, and stale data. Exclude unverified histories.
- [x] Check option viability before paid catalyst analysis. Compare scores for qualifying contracts against the previous sequence.
- [x] Record runtime, request counts, exclusions, Claude tokens, and skipped analyses. Support optional per-scan call limits and a soft token threshold.
- [x] Verify same-session cache reuse. A second scan reused 18 histories and reproduced the same rankings, trade levels, and scores.
- [ ] Verify incremental updates across consecutive live trading sessions against a fresh download.

## 4.2. Expand the stock universe

**Target milestone — v0.4.2**

Keep the current watchlist as the default during the pilot. Check that saved inputs reproduce the same ticker selection for each mode.

- **Manual** — Use the existing configured watchlist.
- **Dynamic** — Rank qualifying symbols by 20-session average dollar volume, breaking ties by ticker.
- **Hybrid** — Combine the dynamic list with the personal watchlist and remove duplicates. Apply the cap to the dynamic portion. Every symbol must pass data-integrity checks.

Consider Hybrid as the default only after comparing coverage, runtime, costs, and outcomes against the original watchlist. The following thresholds are proposals for the pilot.

- [ ] Refresh active optionable US equities weekly through Alpaca's [assets endpoint](https://docs.alpaca.markets/us/reference/get-v2-assets-1) using `status=active`, `asset_class=us_equity` and `attributes=options_enabled`. Exclude OTC listings and make ETF inclusion configurable.
- [ ] Put proposed settings in `universe_config.py`. Recalculate eligibility daily using completed sessions. Start with a $10 minimum close, optional maximum price, at least 252 sessions of history, and 20-session averages of at least 1 million shares and $50 million in daily dollar volume. Calculate dollar volume as the average of daily close times daily volume.
- [ ] Keep stock eligibility separate from contract liquidity. Validate fresh, positive, uncrossed quotes and existing delta and DTE rules. Evaluate 100 minimum open interest, a 10% maximum spread and an optional daily contract volume floor before adopting any filter changes.
- [ ] Pilot 50 symbols, then 100. Review sector coverage, missing data, runtime, costs and candidate quality before expanding to 250 or 500+. Compare the original 15 on identical inputs.
- [ ] Save dated membership, filter settings and rejection reasons for reproducible validation. Test duplicates, threshold boundaries, missing history and failed refreshes. Use membership available on each historical date to avoid survivorship bias.

## 5. Freeze and version the scanner

- [ ] Capture the current formulas, thresholds, weights, caps and fallback behavior before implementation. Review any change to scoring logic separately and obtain explicit approval.
- [ ] Add a scanner version and ruleset versions to reports and saved signals. Include source session, scan time, data availability, score components, eligibility and exclusion reasons.
- [ ] Run syntax checks, the narrowest regression test for each fix, then the full offline suite. The v0.4.1 baseline is 184 passing tests. Add a mocked end-to-end run covering both December candidates and a provider outage.
- [ ] Confirm a clean checkout includes all required modules and dependencies. Tag the verified release and retain the fixture outputs for future comparisons.

## 6. Validate the frozen release

Start forward observation with the first versioned scan. Record every scan, including days with zero candidates. Use one scheduled observation per completed session and identify reruns separately.

- [ ] Report eligible, deferred and excluded candidates separately. Keep waiting and open outcomes visible. Calculate realized results only from completed outcomes.
- [ ] Compare technical score, catalyst-adjusted score and trade quality on the same eligible plans. Report counts, entry rate, T1 and T2 hit rates, mean and median R, and uncertainty by score band.
- [ ] Recalculate rankings offline with one component removed at a time. Compare catalysts, volume, regime and option quality while holding the candidate set fixed. Track Claude calls, cache hits and cost alongside any measured improvement.
- [ ] Review results by setup type, direction, target coverage and availability of daily option volume. Flag sparse groups and repeated signals for the same ticker.
- [ ] Reserve a later time period for independent evaluation. Document the proposed improvement and acceptance criteria before examining that period. Keep underlying-price R and any future option-return study separate. Indicative quotes are screening observations.

The first validation deliverable is a monthly report showing how many plans qualified, how many completed, how outcomes varied by score, and which comparisons still lack enough observations.

## Module reference

- `config.py` — Watchlist, request pacing, and Claude limits
- `scan_controls.py` — Per-scan counters, retries, and usage controls
- `claude_checks.py` — Shared input checks before Claude requests
- `earnings.py` — Calendar freshness and event continuity
- `integrity.py` — Candidate and scan integrity
- `market_regime.py` — Benchmark context
- `volume_targets.py` — Entry ranges and target coverage
- `reporting.py`, `trade_report.py`, `diagnostic_report.py`, `scan_logging.py` — Status, reports, and logging
- `historical_replay.py` — Plan history and replay
- `scanner.py` — Main pipeline
- `technicals.py` — Technical scoring and trade levels
- `market_data.py` — Alpaca daily bars
- `catalysts.py` — News retrieval and filtering
- `claude_ranker.py` — Catalyst analysis
- `options_chain.py` — Option-chain retrieval/filtering/scoring
- `volume_profile.py` — Volume-profile construction
- `claude_volume.py` — Claude volume interpretation
- `claude_usage.py` — Claude token accounting

## Implementation checklist

### 1. Core technical scanner

- [x] Daily Alpaca stock data
- [x] RSI / ATR / EMA / relative volume
- [x] Structure classification
- [x] Relative strength vs SPY
- [x] Technical scoring
- [x] Entry / stop / target generation

### 2. News + catalyst pipeline

- [x] Massive news retrieval
- [x] Target-company relevance filtering
- [x] DIRECT / INDIRECT classification
- [x] News timestamp validation
- [x] Claude catalyst interpretation
- [x] Deterministic catalyst strength
- [x] Catalyst score adjustment
- [x] Catalyst cache

### 3. Options analysis

- [x] Alpaca option-chain retrieval
- [x] Call / put direction filtering
- [x] DTE filtering
- [x] Delta filtering
- [x] Bid / ask spread
- [x] Open interest
- [x] IV vs realized volatility
- [x] Option quality score
- [x] Quote-data freshness

### 4. Earnings risk

- [x] Earnings lookup
- [x] Days-until-earnings
- [x] Contract-vs-earnings handling
- [x] Earnings-data freshness

### 5. Higher-timeframe volume profile

- [x] Alpaca SIP 30-minute bars
- [x] 20D / 60D / 120D profiles
- [x] POC / VAH / VAL
- [x] HVN / LVN detection
- [x] Multi-timeframe confluence
- [x] Entry structure
- [x] Stop structure
- [x] Target structure
- [x] Deterministic volume score
- [x] Claude volume interpretation

### 6. Volume target validation

- [x] Address targets outside profile range
- [x] Extend / adapt historical profile
- [x] Better validate T1 / T2 path
- [x] Avoid extra Claude calls

### 7. Market regime

- [x] SPY trend
- [x] Broad-market context
- [x] Volatility context
- [x] Bullish / neutral / bearish regime
- [x] Bounded effect on trade quality

### 8. Final trade quality

- [x] Technical score
- [x] Catalyst adjustment
- [x] Option quality
- [x] Earnings risk
- [x] Volume adjustment
- [x] Trade-quality score
- [x] Entry-trigger status

### 9. Data freshness / integrity

- [x] 9.1 Daily stock-session alignment
- [x] 9.2 Volume-session alignment
- [x] 9.3 News timestamp integrity
- [x] 9.4 Option snapshot freshness
- [x] 9.5 Earnings-calendar freshness
- [x] 9.6 Overall integrity summary

### 10. Failure resilience

- [x] News API failure isolation
- [x] Claude API failure isolation
- [x] Cache read/write failures
- [x] Validate cached Claude output
- [x] Options API failures
- [x] Volume API failures
- [x] Report-writing failures

### 11. Freeze production logic

- [ ] Stop casual scoring changes
- [ ] Lock formulas / thresholds
- [ ] Version the production scanner

### 12. Validation

- [x] Historical replay
- [x] Avoid look-ahead bias
- [x] Conservative same-bar stop/target handling
- [x] Measure results in R
- [x] Compare scores vs outcomes
- [ ] Identify weak / useless features
- [ ] Forward / paper validation

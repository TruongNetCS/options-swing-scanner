# Options Swing Scanner improvement roadmap

The next release should make three results reproducible from saved inputs. Which candidates qualified? Where was price relative to each entry range? What happened after the scanner first observed the setup?

This plan builds on stages 9–12 in [the implementation checklist](#implementation-checklist). The December 29, 2026 scan and offline regression checks provide the starting examples. The scanner remains analysis-only.

| Order | Milestone | Completion test |
| --- | --- | --- |
| 1 | Protect credentials and history | A failed request exposes no key and a later scan preserves completed outcomes. |
| 2 | Make entry commentary reliable | Every displayed price relationship agrees with Python, including cached reports. |
| 3 | Strengthen data integrity | Incomplete inputs produce explicit, tested decisions before ranking. |
| 4 | Verify volume calculations | Synthetic bars produce the expected price bins, session coverage and target warnings. |
| 4.1 | Prepare for larger scans | A repeat run reuses cached bars, respects request limits and reports incomplete batches. |
| 4.2 | Expand the stock universe | Manual, Dynamic and Hybrid modes reproduce their expected ticker lists from saved inputs. |
| 5 | Freeze a reproducible release | A saved fixture reproduces scores, grades, warnings and candidate order offline. |
| 6 | Measure predictive value | A forward report compares frozen rules against a technical baseline on the same setups. |

## 1. Protect credentials and validation history

Start here because each live run writes logs and reconciles old signals.

- [ ] **Sanitize earnings errors.** In `earnings.py`, return a safe reason code and HTTP status. In `scanner.py`, log those fields. Simulate an HTTP 500 containing a dummy API key and verify it is absent from stdout, stderr, captured logs and reports.
- [ ] **Preserve completed plans.** In `historical_replay.py`, retain terminal outcomes when the rolling 120-bar window advances. For unresolved plans with missing early bars, flag insufficient history. Test that a saved `TARGET_2_REACHED` survives a later scan whose bars begin months after entry.
- [ ] **Preserve the first observation.** Keep the original scan timestamp and scores when the same plan ID recurs. Store later observations separately if needed. Test two scans of the same plan with different news and scores.
- [ ] **Prevent replay look-ahead.** Use the scan timestamp and exchange calendar to find the first eligible full session. Test premarket, intraday, after-close, early-close and weekend scans. A scan at 3:56 p.m. Eastern cannot claim an entry from that day's full bar.

Before any history migration, back up the 43 existing records. Audit them for incomplete windows, intraday observations and eligibility. Preserve uncertain records with explicit flags.

## 2. Make Python authoritative for entry facts

Capture these December 29 cases as offline fixtures before the next scan overwrites the reports.

| Ticker | December 28 close | Entry range | Required result |
| --- | ---: | ---: | --- |
| AMZN | $274.04 | $275.90–$277.12 | Below range by $1.86, waiting for breakout |
| TSLA | $385.83 | $377.68–$380.78 | Above range by $5.05, waiting for support retest |

- [ ] Reuse `calculate_entry_range_status` from `volume_targets.py` before building the Claude payload. Render price, range, distance and trigger status directly from Python in both reports.
- [ ] Limit Claude's volume response to interpretation of support, resistance and risk. Suppress contradictory commentary, including cached responses. Version the cache when changing the schema or prompt.
- [ ] Test both fixtures, exact range boundaries, bearish setups, cache hits and Claude outages. Verify the console, report and saved plan agree.
- [ ] Run deterministic volume calculations independently of the Claude request. Compare current and proposed results on failures. Obtain explicit approval before changing the production adjustment on that path.

## 3. Strengthen checks before ranking

| Component | Work and regression test |
| --- | --- |
| Options | In `options_chain.py`, reject crossed, nonpositive and nonfinite quotes before scoring. A $2.10 bid with a $2.00 ask previously scored 100. Verify a valid neighboring contract survives. |
| Earnings | In `integrity.py` and `reporting.py`, route stale, unavailable and unconfirmed calendars to `WAIT_FOR_EARNINGS_DATA`. Test that none reaches `FINAL_OPTIONS`. Use fiscal period when available to distinguish a new quarter from a revised date. |
| News | Require a full timezone-aware publication timestamp before selection and deduplication. Skip the Claude request if no valid stories remain. Distinguish provider failure from an empty result. |
| Daily data | Verify the expected completed SPY session against the calendar. Record downstream technical errors even after dates align. A forced calculation exception must prevent an overall `PASS`. |
| Liquidity | Show missing daily option volume in the candidate summary and record the scoring components used. December 29 had 50 unavailable volume observations. Keep the existing normalization policy visible. |

## 4. Verify volume profiles and target coverage

- [ ] In `volume_profile.py`, check the final expected regular-session bar against the official close, including shortened sessions. Refresh an incomplete cache even when its file is less than 12 hours old. If coverage still fails, quarantine the profile before scoring.
- [ ] Require sufficient distinct sessions for each advertised 20D, 60D and 120D profile. A single day must never produce three-timeframe confluence.
- [ ] Correct the upper bin boundary using synthetic bars. With $1 bins, all volume from $100.00–$100.20 belongs in the $100–$101 bin. Test exact boundaries, flat bars and conservation of total volume.
- [ ] Compare old and corrected profile levels, entry ranges, scores and rankings on identical inputs before release. Keep target validation report-only. In the AMZN fixture, 504 sessions still covered only 42.5% of T1 and 25.5% of T2. Display the uncovered portion explicitly.

## 4.1. Prepare for larger scans

Future work after volume verification. Keep the existing 15-stock list as the baseline throughout the rollout.

- [ ] Batch and paginate Alpaca historical bars. Cache by symbol and session, update incrementally and respect the existing 20-minute buffer after the official close.
- [ ] Pace requests within the Basic plan limit (currently 200 historical calls per minute). Test throttling, retries, missing pages and stale cache entries. Flag incomplete coverage and exclude unverified inputs.
- [ ] Record runtime, request counts, exclusions by stage and Claude tokens. Test an option viability check after technical screening and before paid analysis. Preserve production scoring and compare results with the existing pipeline.
- [ ] Make Claude usage limits configurable and report skipped analyses. Discovery and liquidity screening use Python only.

## 4.2. Expand the stock universe

Keep Manual as the default during validation. Consider Hybrid as the default only after comparing coverage, runtime, costs and outcomes with the baseline.

| Mode | Ticker selection |
| --- | --- |
| Manual | Existing configured watchlist. |
| Dynamic | Highest qualifying 20-session average dollar volume first, with ticker as the tie-breaker. |
| Hybrid | Dynamic list plus the personal watchlist, deduplicated. The cap applies to the dynamic portion. All symbols must pass data-integrity checks. |

- [ ] Refresh active optionable US equities weekly through Alpaca's [assets endpoint](https://docs.alpaca.markets/us/reference/get-v2-assets-1) using `status=active`, `asset_class=us_equity` and `attributes=options_enabled`. Exclude OTC listings and make ETF inclusion configurable.
- [ ] Put proposed settings in `universe_config.py`. Recalculate eligibility daily using completed sessions. Start with a $10 minimum close, optional maximum price, at least 252 sessions of history, and 20-session averages of at least 1 million shares and $50 million in daily dollar volume. Calculate dollar volume as the average of daily close times daily volume.
- [ ] Keep stock eligibility separate from contract liquidity. Validate fresh, positive, uncrossed quotes and existing delta and DTE rules. Evaluate 100 minimum open interest, a 10% maximum spread and an optional daily contract volume floor before adopting any filter changes.
- [ ] Pilot 50 symbols, then 100. Review sector coverage, missing data, runtime, costs and candidate quality before expanding to 250 or 500+. Compare the original 15 on identical inputs.
- [ ] Save dated membership, filter settings and rejection reasons for reproducible validation. Test duplicates, threshold boundaries, missing history and failed refreshes. Use membership available on each historical date to avoid survivorship bias.

## 5. Freeze and version the scanner

- [ ] Capture the current formulas, thresholds, weights, caps and fallback behavior before implementation. Review any change to scoring logic separately and obtain explicit approval.
- [ ] Add a scanner version and ruleset versions to reports and saved signals. Include source session, scan time, data availability, score components, eligibility and exclusion reasons.
- [ ] Run syntax checks, the narrowest regression test for each fix, then the full offline suite. The previous baseline was 144 passing tests. Add a mocked end-to-end run covering both December candidates and a provider outage.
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

- scanner.py: main pipeline
- technicals.py: technical scoring and trade levels
- market_data.py: Alpaca daily bars
- catalysts.py: news retrieval and filtering
- claude_ranker.py: catalyst analysis
- options_chain.py: option-chain retrieval/filtering/scoring
- volume_profile.py: volume-profile construction
- claude_volume.py: Claude volume interpretation
- claude_usage.py: Claude token accounting

## Implementation checklist

1. CORE TECHNICAL SCANNER
   ├─ Daily Alpaca stock data                    ✓
   ├─ RSI / ATR / EMA / relative volume          ✓
   ├─ Structure classification                   ✓
   ├─ Relative strength vs SPY                   ✓
   ├─ Technical scoring                          ✓
   └─ Entry / stop / target generation           ✓

2. NEWS + CATALYST PIPELINE
   ├─ Massive news retrieval                     ✓
   ├─ Target-company relevance filtering         ✓
   ├─ DIRECT / INDIRECT classification           ✓
   ├─ News timestamp validation                  ✓
   ├─ Claude catalyst interpretation             ✓
   ├─ Deterministic catalyst strength            ✓
   ├─ Catalyst score adjustment                  ✓
   └─ Catalyst cache                             ✓

3. OPTIONS ANALYSIS
   ├─ Alpaca option-chain retrieval              ✓
   ├─ Call / put direction filtering             ✓
   ├─ DTE filtering                              ✓
   ├─ Delta filtering                            ✓
   ├─ Bid / ask spread                           ✓
   ├─ Open interest                              ✓
   ├─ IV vs realized volatility                  ✓
   ├─ Option quality score                       ✓
   └─ Quote-data freshness                       ✓

4. EARNINGS RISK
   ├─ Earnings lookup                            ✓
   ├─ Days-until-earnings                        ✓
   ├─ Contract-vs-earnings handling              ✓
   └─ Earnings-data freshness                    ✓

5. HIGHER-TIMEFRAME VOLUME PROFILE
   ├─ Alpaca SIP 30-minute bars                  ✓
   ├─ 20D / 60D / 120D profiles                  ✓
   ├─ POC / VAH / VAL                            ✓
   ├─ HVN / LVN detection                        ✓
   ├─ Multi-timeframe confluence                 ✓
   ├─ Entry structure                            ✓
   ├─ Stop structure                             ✓
   ├─ Target structure                           ✓
   ├─ Deterministic volume score                 ✓
   └─ Claude volume interpretation               ✓

6. VOLUME TARGET VALIDATION
   ├─ Address targets outside profile range      ✓
   ├─ Extend / adapt historical profile          ✓
   ├─ Better validate T1 / T2 path               ✓
   └─ Avoid extra Claude calls                   ✓

7. MARKET REGIME
   ├─ SPY trend                                  ✓
   ├─ Broad-market context                       ✓
   ├─ Volatility context                         ✓
   ├─ Bullish / neutral / bearish regime         ✓
   └─ Bounded effect on trade quality            ✓

8. FINAL TRADE QUALITY
   ├─ Technical score                            ✓
   ├─ Catalyst adjustment                        ✓
   ├─ Option quality                             ✓
   ├─ Earnings risk                              ✓
   ├─ Volume adjustment                          ✓
   ├─ Trade-quality score                        ✓
   └─ Entry-trigger status                       ✓


9. DATA FRESHNESS / INTEGRITY
   ├─ 9.1 Daily stock-session alignment          ✓
   ├─ 9.2 Volume-session alignment               ✓
   ├─ 9.3 News timestamp integrity               ✓
   ├─ 9.4 Option snapshot freshness              ✓
   ├─ 9.5 Earnings-calendar freshness            ✓
   └─ 9.6 Overall integrity summary              ✓

10. FAILURE RESILIENCE
    ├─ News API failure isolation                 ✓
    ├─ Claude API failure isolation               ✓
    ├─ Cache read/write failures                  ✓
    ├─ Validate cached Claude output              ✓
    ├─ Options API failures                       ✓
    ├─ Volume API failures                        ✓
    └─ Report-writing failures                    ✓

11. FREEZE PRODUCTION LOGIC
    ├─ Stop casual scoring changes
    ├─ Lock formulas / thresholds
    └─ Version the production scanner

12. VALIDATION
    ├─ Historical replay                          ✓
    ├─ Avoid look-ahead bias                      ✓
    ├─ Conservative same-bar stop/target handling ✓
    ├─ Measure results in R                       ✓
    ├─ Compare scores vs outcomes                 ✓
    ├─ Identify weak / useless features
    └─ Forward / paper validation

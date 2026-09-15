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

## Roadmap
OPTIONS SWING SCANNER ROADMAP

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
   ├─ SPY trend
   ├─ Broad-market context
   ├─ Volatility context
   ├─ Bullish / neutral / bearish regime
   └─ Bounded effect on trade quality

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

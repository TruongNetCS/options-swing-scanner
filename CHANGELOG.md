# Changelog

Release notes for [Options Swing Scanner](README.md). The [roadmap](ROADMAP.md) tracks planned work and open verification tasks.

## Unreleased

### Documentation and repository maintenance

- Redesigned the README around a sample scan, scoring methodology, setup instructions, and validation limits.
- Updated the roadmap to distinguish completed engineering work from open validation questions.
- Added a [credential template](.env.example) with empty values for all four providers.
- Expanded Git exclusions for generated reports, local IDE settings, and private configuration.

## v0.4.1 — Development Preview

**December 30, 2026** · First tagged development checkpoint

This preview documents the 15-stock, end-of-day scanner. It ranks setups for review, records why candidates were excluded, and tracks what happened after a plan was first observed. It does not place orders.

### Scanner capabilities

- Screen bullish and bearish setups using price structure, relative strength against SPY, trend, volatility, and volume.
- Evaluate option contracts using expiration, delta, spreads, open interest, and available daily volume. Show when the selected contract crosses earnings.
- Combine company news, Claude interpretation, and Python scoring rules. Use SPY, QQQ, and IWM to assess the broader market.
- Compare entries, stops, and targets against 20-, 60-, and 120-session volume profiles. Flag historical coverage gaps and potential barriers.
- Produce a compact watchlist, a diagnostic report, and a scan log. Save eligible plans for historical replay.

### Reliability and performance

- Verify completed market sessions against the exchange calendar. Reject mismatched quotes, invalid bid/ask prices, and incomplete volume sessions.
- Validate news timestamps before deduplication. Check contract viability before requesting paid catalyst analysis.
- Generate entry status and price relationships in Python so cached commentary agrees with the current plan.
- Correct the allocation of volume at price-bin boundaries and refresh incomplete intraday caches.
- Batch daily market data, reuse verified histories, and retry temporary failures. Report runtime, API requests, exclusions, and Claude usage.
- Preserve first observations and completed outcomes as the replay window advances. Resolve same-bar stop and target collisions conservatively.

### Verification and limitations

- **184 offline tests passed** at this checkpoint.
- A repeat scan reused all 18 daily histories, including three benchmarks. Candidate rankings, scores, and trade levels matched the first run for that session.
- Predictive performance remains unverified. Replay measures underlying stock moves in units of initial risk. It does not estimate option-contract returns.

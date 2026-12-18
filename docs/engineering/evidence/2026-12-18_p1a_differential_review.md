# P1-A post-merge differential evidence

**Recorded 2026-12-18.** Both comparisons use pre-merge main `f462266db661851a5a09f8001f3b34629b57e9ee` as the old revision and the PR #22 merge `7ff76f0b06ee9a71fb6ca880b85ca29a7ff90550` as the new revision. Their `backtest/engine.py` Git blob IDs are `879755d1413972c47cbb7f80ed2f86b84e6e9051` and `a1793420aad3280091e0d696835f402b7d6e7b5a`, respectively. [PR #22 merge](https://github.com/CodeByD3v/DaevAI/pull/22)

## Externally reported review

The owner supplied the totals below from a separate review after the PR #22 merge. The original session’s executable, seeds, environment, commands, category definitions and per-scenario output were unavailable at closeout. These figures are externally reported and have not been independently reproduced.

| Comparison | Externally reported result |
| --- | --- |
| Old engine versus merged engine in trade compatibility | 400 scenarios, 3,237 trades and 439 liquidations. Trades and equity curves reportedly matched exactly. |
| Equal mark and trade observations | 400 scenarios, 276 exact matches and 124 differences reported as intentional. |
| Breakdown of the 124 differences | Reported buckets of 86, 4 and 34. They sum to 124, and 276 + 124 accounts for all 400 scenarios. The original bucket definitions, case assignments and reasons remain unverified. |

## Reproducible closeout probe

The retained probe extracts the two exact source revisions using `git archive` and runs fresh Python subprocesses. It uses synthetic hourly OHLC, scripted entries and a synthetic funding schedule. The trade check compares the legacy trade columns and the entire equity curve. The equal-observation check runs both modes on the merged code and copies trade OHLC into marks. It uses exact equality for the legacy trade projection and equity curve, and a tolerance of `1e-9` only to classify the sign of final-equity differences.

```powershell
python -B docs/engineering/evidence/p1a_differential_probe.py
```

| Check | Seed | Actual observed result |
| --- | ---: | --- |
| Old trade versus merged trade | 202612181 | 400/400 exact projected trade and equity matches across 6,050 trades and 1,034 liquidations. |
| Merged trade versus mark with equal OHLC | 202612182 | 37 exact matches and 363 differences across 400 scenarios. Final mark equity was higher in 32 and lower in 331. |

The probe ran on Windows build 26300 with Python 3.11.9 and Git 2.55.0.windows.5. It used the in-memory engine entry point. A repeat run matched the retained JSON exactly. [Executable source](p1a_differential_probe.py) · [Observed results](2026-12-18_p1a_differential_results.json)

### Representative numerical fixtures

The following fixtures show three verified mechanisms in the new probe. Their relationship to the three externally reported counts is unknown.

| Mechanism | Equal-observation setup | Trade result | Mark result |
| --- | --- | --- | --- |
| Inferred liquidation fill reference | Long at 100, quantity 2, stop 65, liquidation threshold 70 and observed low 69. | Liquidation fills at 70. Total fees 1.60, final equity 938.40. | Liquidation triggers at 70 and uses the trade low 69 as the modeled fill. Total fees 1.58, final equity 936.42. |
| Simultaneous adverse exits | Same OHLC and quantity, with a nearer stop at 85. Both the stop and liquidation are reachable intrabar. | The nearer stop fills at 85. Final equity 969.63. | The modeled liquidation at 69 has the worse cash outcome. Final equity 936.42. |
| Causal entry sizing and later exposure | A opens at 100 and later stops at 90 during the same bar in which B opens at 100. B subsequently reaches a 120 target. | A stops at 90. B sizes to 1.85734 after A’s later stop loss enters the sizing balance. Final equity 965.5196256. | A stops at 90. B sizes to 1.99860 from the opening budget. Its larger later gain brings final equity to 968.322224. |

Conservative liquidation modeling changes individual event and cash outcomes. Changes to timing and sizing feed into subsequent exposure, fees and the portfolio path. The third fixture shows how aggregate mark-mode returns can be higher even with the same stop outcome for A. Neither sample estimates venue performance or shows a profitability effect.

### Scope and limitations

The new seeds and distributions are independent of the unavailable review. Its 363 differences are counted mechanically and were not all attributed to a specific mechanism. The three examples are checked explicitly. The probe exercises the legacy financial projection with synthetic, bounded in-memory data and compatibility funding. It does not reproduce the original buckets, the CLI, a PostgreSQL evidence registry, venue provenance, strict-funding qualification, actual exchange liquidation fills, paper parity, holdout results or production operation. Those areas retain their separate evidence and gates. [P1-A acceptance record](../P1A_MARK_PRICE_LIQUIDATION_ACCEPTANCE.md)

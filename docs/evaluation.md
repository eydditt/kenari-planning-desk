# Evaluation report

## Method

The supplied baseline client and Kenari planner ran the same simulator engine and the same starting state per scenario, one day at a time. The planner received only the daily briefing, master data and supplied history. Hidden ground-truth events were used after extraction to score message correctness. Each draft passed the local contract check and the simulator dry run before it was submitted. The stress scenario perturbs practice demand and adds two newly worded disruptions. Two separate demand scenarios were available for practice. The fresh run used independent generated demand and its own event sequence.

| 25-day scenario | Baseline cost | Desk cost | Cost change | On-time baseline → desk | Shortage events baseline → desk |
| --- | ---: | ---: | ---: | ---: | ---: |
| Practice 1 | RM 60,669.20 | RM 53,199.03 | −12.31% | 32.8% → 75.0% | 18 → 0 |
| Practice 2 | RM 63,309.82 | RM 32,152.46 | −49.21% | 61.3% → 87.1% | 2 → 0 |
| Stress test, seed 603 | RM 63,121.08 | RM 49,137.70 | −22.15% | 29.7% → 73.4% | 16 → 0 |
| Independent run, seed 3815564054 | RM 19,571.75 | RM 24,788.72 | +26.66% | 68.4% → 100.0% | 8 → 0 |

On-time percentages use the simulator's denominator of all orders. Baseline shortage units were 2,711, 153, 2,670 and 2,376 respectively. The desk recorded zero shortage units in all four. On the independent run 57 of 57 orders finished on time and no constrained runs were reported.

## Message quality and response time

| Scenario | Exact labelled field matches | Planner p95 |
| --- | ---: | ---: |
| Practice 1 | 13 / 14 | 50.0 ms |
| Practice 2 | 18 / 19 | 36.9 ms |
| Stress test | 15 / 16 | 62.1 ms |
| Independent run | 5 / 5 | Dashboard API median 9.8 ms, maximum 25.7 ms |

The three practice/stress misses were the same repeated S2 maintenance message. It said the oven was down for about two days. Ground truth also included a third day at half capacity, which the message did not specify. The parser displayed an estimate flag and re-evaluated once the current station status changed. The exact-field check compares type and known station, dates, components and quantities where applicable. Public sample messages and the custom outage and stock hold cover English with selected Malay patterns.

A test of the practice outage injected through the dashboard API returned the revised plan in 44.6 ms from request to response on the local Windows machine. It confirmed S2 production was removed, a station diff appeared and the old approval ticket was rejected. The slowest planner calculation across the three benchmark sets was 66.5 ms. These timings exclude browser rendering and user approval. The polled browser refresh is configured for two seconds.

Ten automated tests passed, covering malformed plan proposals, supplier-delay cascades, BOM changes, ambiguous and hostile inbox text, a Malay date range, role checks, concurrent polling, stale approval, and optional advisory fallback. Against mocked provider responses the advisory accepted a literal quotation and rejected a fabricated one. It also stopped instruction-like text before a provider call and fell back after two mocked timeouts. The submitted runs used no live model calls, so model hallucination frequency is unmeasured. Accepted model output cannot alter facts or a plan.

## Where the desk loses cost

On the fresh independent run, late penalties fell from RM 18,450 to zero, but the planner spent RM 23,440 in expedite premiums. Holding cost rose from RM 1,121.75 to RM 1,348.72. Individually reasonable expedite orders can overstate their combined savings because several components can serve the same late job and the current heuristic assesses each item's penalty exposure separately. A follow-up should compare groups of expedited versus regular purchase decisions against the same projected schedule.

In practice 1, practice 2 and the stress run the simulator curtailed 20, 9 and 13 requested runs respectively across the 25 days. Cuts can come from the simulator's actual WIP, stock and capacity differing from the forecast. The dashboard shows the dry-run results before approval, which preserves the distinction between projected and feasible runs.

## Reproduce

- `python -m unittest discover -s tests -v` checks the offline and mocked cases.
- `python evaluate.py` writes `evaluation-results.json` for both supplied practices and the custom stress test.
- `python live_run.py scenarios/unseen-run.json --output replay-results.json` replays the packaged independent fixture.
- `python live_run.py --fresh --output fresh-demo-results.json` generates a new scenario on demand. The included live-run log was collected across 25 days through the actual local planner HTTP routes with automated approval in simulation. It does not substitute for a lecturer-led live demonstration.
- To recompute the four-way baseline comparison, run `python evaluate.py --extra-scenario scenarios/unseen-run.json --output full-evaluation.json`.

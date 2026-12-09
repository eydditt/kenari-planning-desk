# Kenari Planning Desk design

## Users and decisions

- Production planners need the next station queue, route WIP, available minutes and risk by order.
- Materials planners need expected consumption, stock, adjusted arrivals and reasoned purchase proposals.
- A planner with approval access checks urgent orders, uncertain events, overtime, expedite premiums and constrained runs before commitment. Viewers can monitor the resulting draft.

## Architecture and handoff

```mermaid
flowchart TD
    S["Factory simulator"] --> B["Briefing, master data and KPIs"]
    H["Demand and supplier history"] --> P["Rolling production and replenishment planner"]
    B --> E["Inbox fact extraction"]
    B --> P
    E --> P
    E --> A["Optional AI advisory review"]
    P --> D["Dashboard draft and changes"]
    A --> D
    D --> V["Human approval and preflight"]
    V --> S
```

The simulator adapter uses the supplied engine directly in embedded mode and HTTP endpoints in API mode. It reads master data and a daily briefing, projects station and material constraints, compares six scheduling candidates, and displays the first day's draft alongside tomorrow's projected queue. A fresh briefing produces a new draft revision and an order, station, run and purchasing comparison against the last observed draft.

| Dashboard view | Planner decision |
| --- | --- |
| Overview | Review today's runs, tomorrow's projection, KPI totals, purchase reasons and approval flags. |
| Materials | Expand a material to see daily balances before proposed purchases, product and order demand, promised and adjusted purchase-order arrival dates and the proposed buy. |
| Job queue | Compare due dates, rush priority, stage WIP, projected completion and reasons for risk. |
| Stations | Check current status, projected return to full service, remaining minutes, overtime and five future capacity estimates. |
| Changes & inbox | Read each source message alongside extracted facts and uncertainty. Compare the previous and current revisions to see affected orders, stations, runs and purchases. |

## Planning logic

The parser recognises capacity losses, ECNs, delayed supplier windows, quality holds, yield changes and order updates in the fixture wording and selected Malay patterns. It retains facts as days advance. The current order book is authoritative for quantities, dates and priority. Ambiguous statements stay in the review queue. Station status in the briefing anchors today's capacity, while message dates drive the future estimate.

The material planner projects known order consumption through station-specific BOMs, with a forecast buffer based on 60 working days of historical orders. Past actual-versus-promised supplier leads influence purchase ETAs. It applies announced delays to affected open POs and evaluates purchase timing, minimum lots, order multiples and the expedite premium against estimated penalty exposure. Historical demand is a daily average. Maintenance history is supplied context and is outside the forecasting calculation.

The production planner models route order, WIP, stock, expected scrap, station availability and sequence-dependent setups. It compares balanced, deadline-first and throughput rules, each with and without urgent overtime. It scores estimated lateness and overtime over six days. This is a heuristic with rolling reprioritisation. The cost report comes from the simulator.

## Approval and security

- The dashboard binds to local loopback. A generated bearer token provides planner access by default. Operators can set `KENARI_PLANNER_TOKEN` and a distinct `KENARI_VIEWER_TOKEN` in the environment. Viewer access is read-only.
- JSON action bodies are limited to 4 KB. The browser renders inbox text and AI output as text, and the dashboard sets a restrictive Content Security Policy.
- The app checks plan shape, day, known orders and eligible stations, integer quantities, overtime bounds, and permitted suppliers and lot sizes. It dry-runs the draft and checks the result. Approval requires the current revision, a matching dry-run ticket and explicit acknowledgement of constrained runs. It refreshes the briefing and rechecks the dry run before writing.
- A single desk serialises those actions locally. The supplied remote API enforces the day and one pending auto-clock plan but offers no atomic same-day revision check. In the small interval between final read and remote commit, a new upstream event can supersede the draft. Run with a controlled simulator endpoint. Production would need a server-side revision precondition, authenticated identities and durable approvals.
- AI credentials are environment-only. With opt-in advisory enabled, send only fictional or approved message text to the provider. Keep the simulator on a trusted local or private origin. The supplied simulator has no authentication of its own.

## Load and failure handling

The dashboard polls every two seconds. The desk coalesces readers using a 0.7-second snapshot cache and recomputes when the briefing fingerprint changes. The HTTP server permits 20 concurrent requests with a 24-connection backlog and returns retryable overload feedback. Planner actions wait up to two seconds for the shared lock. Simulator HTTP I/O uses a three-second socket timeout. On a timeout or changed draft, the desk rejects the action and the planner refreshes before approving again. Fifteen concurrent reads were exercised in the automated test.

The target is under one second to compute a local replan and under three seconds for a normal active browser to pick up a remote event via polling on a responsive local simulator. The evaluation reports measured compute time and the direct practice injection-to-response path. The polling target is an estimate. This single-process desk keeps history and draft approval state in memory. Multi-instance deployment would need shared event and approval state, a worker queue and authenticated gateway.

## AI harness

The system does forecasting, capacity arithmetic and validation in Python. The optional LLM helps a human classify uncertain inbox wording. It gets one bounded, untrusted message, a versioned instruction and a strict JSON schema for a category and a literal quotation. Known instruction-like or oversized messages stay local. The model has no tools and no plan-write path. Code verifies both the schema and that the evidence appears verbatim in the source. An advisory classification can still be wrong. The planner checks it against the sender.

To enable in Windows CMD, set `KENARI_ENABLE_AI=1` and an `OPENAI_API_KEY` privately before starting. `KENARI_MODEL` overrides the default `gpt-5.4-mini`. The harness uses a two-second socket timeout per attempt, retries eligible transient failures once, caps response tokens, serialises AI requests, caches by message text and limits the session to 100 cached reviews. It logs prompt version, outcome and, on success, token counts and request timing. If unavailable, the desk preserves deterministic planning and displays manual-review guidance. See `ai_review.py` for the prompt and schema and `inbox.py` for the deterministic extraction rules.

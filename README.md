## Kenari Planning Desk

A planning desk for Kenari Electronics, a fictional electronics manufacturer. It turns the simulator briefing and inbox into a rolling production and purchasing plan, presents the trade-offs to a planner and submits a validated plan after approval.

## Run on Windows

1. Extract the whole submission ZIP using **Extract All**.
2. Open the extracted `factory-sim` folder and double-click **START_KENARI.cmd**. Python 3.10 or newer must be installed. The embedded practice mode uses the Python standard library and needs no Docker, API key or internet connection.
3. Keep the command window open. If the browser does not open, copy the full local URL printed in the window into the address bar. The URL carries a temporary planner token for that session.
4. Select **Validate plan**, review the dry-run constraints and approval flags, then choose **Approve and submit**. In embedded practice mode, approval advances the simulator one working day.
5. In the practice toolbar, use **Inject S2 outage** to create a same-day disruption. Open **Changes & inbox** and expand the before/after tables. **Materials**, **Job queue** and **Stations** show the operational consequences.

From Windows CMD in the extracted folder:

```bat
START_KENARI.cmd
python -m unittest discover -s tests -v
python evaluate.py
python live_run.py scenarios/unseen-run.json --output replay-results.json
```

Use `START_KENARI.cmd --port 8092` if port 8091 is occupied. The rehearsal fixture is `scenarios/live-rehearsal.json`. The independent fixture in the command above captures the once-generated assessment run for replay. To generate a new scenario during a demonstration, run `python live_run.py --fresh --output fresh-demo-results.json`.

## Lecturer scenario

For a supplied scenario JSON, run `START_KENARI.cmd --scenario "C:\path\to\lecturer-scenario.json"`. For a running simulator API, run `START_KENARI.cmd --sim-url http://127.0.0.1:8090`, replacing the origin with the lecturer's simulator origin. Both launch modes use the browser workflow and keep practice buttons disabled. An auto-clock simulator queues the approved plan for the end of its current day.

To run the supplied simulator as a separate local service, install its dependency with `python -m pip install -r requirements.txt` and start it with `python app/server.py`. The included Docker Compose file is an alternative for the simulator. Start the planning desk separately with the API-mode command above.

## Submission contents

| Deliverable | File |
| --- | --- |
| Original Capstone 3 brief | [docs/assignment-brief.md](docs/assignment-brief.md) |
| Design, dashboard walkthrough, security, load and AI harness | [docs/design.md](docs/design.md) |
| Baseline comparisons, failure analysis and live-run evidence | [docs/evaluation.md](docs/evaluation.md) |
| Optional model cost and assumptions | [docs/cost-estimate.md](docs/cost-estimate.md) |
| Demonstration steps | [docs/demo.md](docs/demo.md) |
| Raw practice and stress results | [evaluation-results.json](evaluation-results.json) |
| Raw 25-day fresh-scenario run | [live-run-results.json](live-run-results.json) |

Optional AI review is off by default. The solver and all approval steps run offline. The simulator has no external order or procurement side effects. AI assistance was used to review and complete the implementation, tests and documentation.

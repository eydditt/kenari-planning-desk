# Live demonstration

1. Extract the ZIP and double-click `START_KENARI.cmd` inside `factory-sim`. Keep the command window open.
2. On **Overview**, point out today's draft, tomorrow's projection, the RM cost and the approval flags. Under **Job queue**, open the view of due dates and WIP. Under **Materials**, expand one item for demand sources, PO arrivals and proposed purchasing.
3. Return to the practice toolbar and choose **Inject S2 outage**. Show the new revision in **Changes & inbox**, expand **Stations** and **Runs**, and explain why the new draft drops S2 runs. Point out the timing and expected recovery.
4. Select **Validate plan**. Review the dry run, acknowledge cuts if the checkbox appears, and choose **Approve and submit**. The embedded simulator advances a day. Explain why the approval step matters for overtime and expedite decisions.
5. For the lecturer's unseen scenario, use the supplied JSON or API origin as documented in the README. Demonstrate the same planner actions. If a lecturer scenario is unavailable, generate another fresh scenario in CMD with `python live_run.py --fresh --output fresh-demo-results.json`. That script records a complete rehearsal through the local dashboard API and automatically acknowledges the run constraints in simulation.
6. Report the measured baseline comparisons and one limitation. In the independently generated run, all 57 orders were on time, but the expedite bill raised total cost above baseline. A roughly two-day maintenance estimate also missed the additional half-capacity day in the practice ground truth.

The booklet and scripts support a live demonstration. The included recorded results cover a simulated run using a randomly generated independent fixture. The graded live run uses the lecturer's scenario if one is provided.

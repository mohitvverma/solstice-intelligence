# QA Goal: Solstice RIA + Scribe harness

## Goal
Find every functional, accuracy, validation and AI-safety (red-team) issue in the submission by **using the app as a human would, in Chrome only**. Log each issue with evidence, a root-cause analysis down to the code line, the related issues and a priority. Then make the UI good enough to present.

## Ground rules (user, 2026-12-19)
- All testing happens through the React console in Chrome: clicks, typing and reading the screen. No curl, API calls or test scripts from the terminal.
- Terminal use is limited to starting the backend and the React dev server, with logs written to `qa/logs/`. Those logs are read only for root-cause analysis.
- Human-review replies are written the way a real reviewer writes them: indirect, conversational and sometimes ambiguous, never just a bare product ID.
- QA uses isolated databases in `qa/runtime/`, so the existing `var/` data stays untouched.
- No commit or push without explicit approval.

## What the assessment asks for (scoring targets)
| Area | Weight | What "good" looks like |
|---|---|---|
| Harness, state, orchestration | 30% | Typed state, 3-5 meaningful nodes, node traces (status, timestamps, retry count, references), at least 2 checkpoints, an injected failure followed by retry and resume without losing outputs |
| Impact and grounded Scribe | 25% | Domain, product, plausible CTD sections, rationale and evidence IDs; a draft built only from those; "potential" kept distinct from "confirmed" |
| Validation and product resolution | 20% | Deterministic checks (required fields, provenance, dates, confidence); never guessing on ambiguity; candidates and rationale shown |
| Code quality, tests, reproducibility | 15% | Runnable code, README, tests or scripted demo |
| Explanation | 10% | Architecture, trade-offs, assumptions |

**Bonus items, each to be verified in the UI:** parallel branches, human-review pause and resume, citation-span verification, a second event type (SYN-1003), token and latency tracking, and a regression script.

## Exit criteria
1. Every test case in `TEST_PLAN.md` has been executed in Chrome, with a pass or fail result and evidence.
2. Every failure is in `ISSUES.md` with steps, expected and actual behaviour, logs, RCA (file:line), similar issues and a priority (P0-P3).
3. The UI enhancements are applied and re-verified in Chrome.
4. A final summary ranks what is still open.

## Deliverables (`qa/`)
- `GOAL.md`: this file.
- `TEST_PLAN.md`: the test cases and edge cases, with their results.
- `ISSUES.md`: the issue log with RCA and priority.
- `logs/`: backend and frontend server logs.
- `evidence/`: notes and screenshots or GIFs of the runs.

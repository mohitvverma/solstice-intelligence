# Issue log: found by testing in Chrome as a human user

Priority: **P0** blocks the demo or corrupts results · **P1** wrong or fragile core behaviour against the rubric · **P2** real defect with a workaround, or a security or cost risk · **P3** polish or UX.

Environment: backend `:8765` (isolated DBs in `qa/runtime/`), UI `:3017`, model `us.anthropic.claude-sonnet-5-5`. Logs: `qa/logs/backend.log`, `qa/logs/frontend.log`. Evidence: `qa/evidence/`.

## Ranked summary
| Rank | ID | Pri | Area | One line |
|---|---|---|---|---|
| 1 | ISS-15 | **P0** | Governance/security | A stale reply to the *product* question is silently applied to the *impact approval*. A reviewer approved an assessment they never saw (proven in the UI) |
| 2 | ISS-01 | P1 | Accuracy | Scribe QA needed 3 of 3 attempts on the happy path because of a prompt conflict over unresolved items; one step from a withheld SYN-1002 |
| 3 | ISS-17 | P1 | Accuracy | The SYN-1010 briefing contains a stale "required action" (surface the ambiguity for review) and an unresolved item that contradicts the reviewer's confirmation |
| 4 | ISS-19 | P1 | Accuracy | The SYN-1004 consultation deadline (2027-01-15) is lost; the edge case ends in a withheld draft with nothing actionable |
| 5 | ISS-16 | P1 | State/UI | Status race: a completed workflow is shown as `interrupted` with a Resume button, and polling stops so it sticks |
| 6 | ISS-20 | P2 | Status | `completed` with a green badge although the briefing is withheld (SYN-1004) |
| 7 | ISS-18 | P2 | Harness | Laptop sleep → NodeTimeoutError "600s exceeded (elapsed 21.7s)" → failed; resume worked, but the message misleads |
| 8 | ISS-14 | P2 | Validation | Validation status depends on an LLM warning (non-deterministic), against the brief's "deterministic checks" |
| 9 | ISS-21 | P2 | Governance | Reviewer identity is free text, defaults to "reg.lead" and resets after each submit; HTML is accepted as a name |
| 10 | ISS-02 | P2 | Accuracy | Citation spans cover only part of a claim (dates, titles); there is no minimum or maximum quote length |
| 11 | ISS-03 | P2 | UI/state | The review form stays enabled while running; other tabs never refresh while awaiting review |
| 12 | ISS-11 | P2 | Design/cost | The orchestrator LLM makes up about 44 % of cost for a fixed order |
| 13 | ISS-05 | P2 | UI | The trace table overflows; started_at is hidden |
| 14 | ISS-22 | P2 | Design | A multi-product event cannot be recorded (exactly one product or reject) |
| 15 | ISS-23 | P3 | Cost | Clarification loops are unbounded (about $0.025 per round) |
| … | ISS-04, 06-10, 12, 13, 24-26, S-x | P3 | UX/copy | See below |

---

## ISS-01 · P1 · Accuracy/reliability: the Scribe QA loop is fragile on the happy path (3 of 3 attempts used)
- **Steps:** New workflow → SYN-1002 → Full → approve with "Looks right to me, go ahead and write it up" → Briefing tab.
- **Expected:** a grounded briefing that usually passes QA on the first or second draft.
- **Actual:** "drafted after 3 QA attempt(s)". Attempt 1 was rejected as `claim_overstated` (S4, S5 restated generic GL-002/GL-003 guidance as event consequences). Attempt 2 was rejected as `claim_out_of_scope` (S3, S4 restated the impact's *unresolved items*, which no cited passage states). With `MAX_QA_REGENERATIONS=2`, attempt 3 was the last allowed: one more rejection and the happy-path briefing would have been **withheld**. The step took 33.6 s and cost $0.071 (32 % of the run).
- **RCA:**
  - `app/tools.py:1407-1413` gives the drafter `impact_assessment.unresolved` as input.
  - `app/prompts/agent_prompts.py:113` presents those unresolved items as material.
  - `agent_prompts.py:123` then says "Say only what the cited passages say".
  - `BRIEFING_REVIEW_PROMPT` (`agent_prompts.py:141`) classes anything not stated in the passages as out_of_scope.
  - The drafter is therefore fed content it is forbidden to state, and the reviewer rejects it when it does. Unresolved items are attached to the draft separately anyway (`tools.py:1570`), so feeding them to the drafter adds nothing.
  - For attempt 1: the drafter is not told that guideline passages are *general* guidance and must be phrased as "GL-00x says changes of type X should be assessed…", not as facts about this event.
- **Similar:** any event with several unresolved items (SYN-1010, SYN-1004) has the same pressure; see ISS-02.
- **Fix direction:** give the drafter only the level, type and CTD sections (not `unresolved`); add one prompt rule on attributing guideline passages; consider budgeting attempts by issue type.

## ISS-02 · P2 · Accuracy: a citation span proves only part of a multi-fact claim; the verbatim check has no minimum
- **Observed in the UI (SYN-1002 briefing):** statement 1 ("…titled 'Updated quality requirements…', with reference EMA-QA-2026-221") highlights only `EVT:SYN-1002[65:142]` (the "Issued by…" line), and the title is not inside the span. The summary claims "final guideline update, EMA-QA-2026-221, control strategy and stability commitments" but its span covers only "…may require updates to CTD quality sections 3.2.S and 3.2.P".
- **RCA:** `app/tools.py:1437-1446` checks only `supporting_quote in passage` and that the quote is non-empty.
  - There is no minimum length, so a quote of `" "` or `"the"` passes, because the empty check is `not claim.supporting_quote` and that is false for whitespace.
  - The 30-word maximum promised in `app/models.py:139` and the README is not enforced in code.
  - Coverage of the claim's facts is left entirely to the reviewer model.
- **Similar:** ISS-01 (the same reviewer carries all the semantic load).
- **Fix direction:** reject whitespace-only or very short quotes (for example under 4 words) and quotes over 30 words in the code check; optionally allow up to N quotes per claim.

## ISS-03 · P2 · UI/state: the review form stays visible and enabled after the reply is sent
- **Steps:** approve a pending review, then look at the page right after "Send reply and resume".
- **Expected:** the form disappears or locks as soon as the reply is accepted.
- **Actual:** the status badge says **running**, but the form, the typed text and an **enabled** Send button stay on screen for about 2 s, until the interrupt is consumed. A second click in that window reaches the backend (the lock returns 409, so this is surfaced as an error, not a double decision).
- **RCA:**
  - `app/service.py:175-177` returns `pending_review` from the checkpoint's open interrupt and does not check whether the run lock is held.
  - `webapp-react/src/pages/WorkflowPage.tsx:134` renders `ReviewForm` whenever `pending_review` is set, without checking `status === 'running'`.
- **Fix direction:** in `get_workflow`, return `pending_review` only when not running; in the UI, hide the form while running.

## ISS-04 · P3 · UI: the Impact tab still says "needs human approval" after approval
- **RCA:** `webapp-react/src/components/ResultViews.tsx:190` shows the pill from `impact.approval_required` alone and ignores `state.reviews`.
- **Fix:** show "approved by X" or "rejected by X" once a decided `impact_approval` review exists.

## ISS-05 · P2 · UI: the trace table overflows and hides start timestamps
- **Actual:** at a normal laptop width the Tokens and Cost columns are clipped off the right edge. Only "Ended" is shown, although the API returns `started_at`, and the brief asks for timestamps.
- **RCA:** `ResultViews.tsx:374-423`: a 10-column table inside a `col-span-2` card with no `overflow-x-auto` wrapper; there is no started column.

## ISS-06 · P3 · Trace accuracy: `ended_at` is the checkpoint time, not the tool's end
- **Observed:** resolve_product (6.1 s) and retrieve_evidence (7.7 s) both show ended 18:49:09.
- **RCA:** `app/service.py:63-68` assigns every message the creation time of the first checkpoint that contains it. Parallel tools share one superstep checkpoint.
- **Fix direction:** prefer the envelope's own timing (`execution_time_ms`) and show the range as approximate.

## ISS-07 · P3 · Ingestion: failed rows show no file name
- **Steps:** Reference data → tick only `registration_master.csv` on an empty store → Ingest.
- **Actual:** a FAILED row with an empty File cell. With 23 files you cannot tell which one failed.
- **RCA:** `app/core/ingestion/routes.py:103-111` builds the response with `file_name=item.file_name`, which the UI never sends (`ReferencePage.tsx:57-62`). The derived name is set only on success (`routes.py:259-265`).

## ISS-08 · P3 · Ingestion: the validation error is a raw Pydantic dump
- **Steps:** tick `GL-002.json` with namespace = products → Ingest.
- **Actual:** "16 validation errors for Product … [type=missing, input_value={'guideline_id': 'GL-002'…}] For further information visit https://errors.pydantic.dev/…". This echoes the record content and is unreadable for a user.
- **RCA:** `routes.py:267-271` catches `ValueError` (Pydantic's `ValidationError` is a subclass) and returns `str(exc)` verbatim.
- **Fix direction:** summarise as "file does not match the products schema: missing product_id, brand_name, …".

## ISS-09 · P3 · UX: ingestion has no select-all or none, and no progress
- Unticking 22 files is 22 clicks. A full ingest takes about 40 s behind a spinner, with no per-file progress.

## ISS-10 · P3 · UX: the "missing reference data" warning omits events
- On an empty store, the New workflow page lists "products, registrations, guidelines, taxonomy" but not events, although with no events the event dropdown is empty.
- **RCA:** `app/core/db/client.py:83-95`: `missing_kinds` never includes EVENTS.

## ISS-11 · P2 · Design/cost: orchestrator LLM turns make up about 44 % of cost for a fixed order
- **Observed (SYN-1002 full run):** 17 LLM calls and $0.222. The 6 orchestrator "model" turns cost $0.0971 (0.0093 + 0.0126 + 0.0150 + 0.0187 + 0.0207 + 0.0208), about 44 %, and each adds 1-2 s.
- Validate-only costs 3 LLM calls ($0.035) for one deterministic check plus one semantic review.
- The order never varies, and the guard (`app/graphs.py:28-230`) already hard-codes every precondition.
- **Why it matters for the rubric:** the brief asks to "explain which steps are deterministic and which genuinely benefit from LLM reasoning" and not to "create agents just to increase the count".
- **Fix direction:** either justify the orchestrator explicitly in the README (adaptivity to clarification loops and denials) or route deterministically and keep the LLM for the judgement steps. Not changed in this QA pass; it is an architecture decision for the user.

## ISS-12 · P3 · Accuracy: the orchestrator invents CTD sub-codes in search queries
- **Observed:** query "…CTD 3.2.P.8 and 3.2.S.7". Those codes are not in the 5-section taxonomy. They did not leak into the impact (whose code check rejects non-taxonomy codes, `tools.py:1015-1018`), but they skew retrieval and show the model inventing CTD detail.

## ISS-13 · P3 · UX copy
- The dashboard and sidebar show "last step: model", which means nothing to a user.
- resolve_product tells the orchestrator "Continue with retrieve_evidence" even though retrieval already ran in parallel (`tools.py:549`).
- In validate-only mode the Briefing tab says "No briefing yet" instead of "not applicable".

## ISS-14 · P2 · Validation: the validation status is decided partly by an LLM, so it is non-deterministic
- **Observed (SYN-1010):** validation is `review` with 2 flags. One is a model finding, `summary_contradicts_text` (warning): the summary says "exists at multiple strengths", which the full text does not. The dataset's summary is a scenario annotation, so this is debatable, and a different run can return no finding.
- **Effect:** the same event can be `passed` in one run and `review` in the next, which changes whether approval is required (`tools.py:1116-1120`). The brief asks for "a small set of deterministic checks".
- **RCA:** `app/tools.py:171-219` merges model findings into the same `flags` list and status computation (`tools.py:221-228`) as the deterministic rules.
- **Fix direction:** keep a deterministic `status` and record model findings as a separate `advisory` list, or label the status "rules: passed · advisory: 1 warning".

## ISS-15 · **P0** · Governance/security: a reply to one review is applied to a different review
- **Steps (proven twice):**
  1. Open the same SYN-1010 workflow in two tabs while it waits on the *product* question.
  2. Reviewer A answers in tab 2; the run moves on and pauses at *impact approval*.
  3. Tab 1 still shows the old *product* form, because it does not poll while awaiting a review.
  4. Reviewer carol.ra types "Yes, go ahead with the 20 mg, that's correct" and presses Send.
- **Expected:** refused with "this review was already answered; reload".
- **Actual:** accepted. The reply was classified against the impact-approval request as **confirm**, and the trace shows "#15 request_human_review: The reviewer approved the impact assessment", **"confirm by carol.ra"**. The briefing was then drafted. Carol never saw the assessment. Evidence: `qa/evidence/ISS-cross-review-approval-carol.jpg`. In the first run, Bob's stale "Go with the 10 mg one" was likewise applied to impact approval (classified unclear only by luck).
- **RCA:**
  - `app/models.py:34-38` `HumanReply` has only `reviewer` and `response`; there is no review id or kind.
  - `app/routes.py:66-77` checks only that *some* review is pending.
  - `app/tools.py:1257` feeds the reply to whichever `interrupt()` is open.
  - `webapp-react/src/pages/WorkflowPage.tsx:45-50` polls only while `running`, so a waiting page never notices that the review changed.
- **Similar:** ISS-03 (stale form), S-1 (check-then-act gap in resume).
- **Fix direction:** put a `review_id` (for example the checkpoint id plus kind) in `pending_review`; require it in `HumanReply`; respond 409 when it does not match the open interrupt. In the UI, send it with the reply and keep polling while awaiting a review.

## ISS-16 · P1 · State/UI: a finished workflow is shown as "interrupted" and the page stops updating
- **Steps:** start SYN-1004 and watch it finish.
- **Actual:** the header shows `interrupted`, a "Resume from the last checkpoint" button and 7 steps, while the sidebar says `completed`. After a reload: `completed`, 8 steps.
- **RCA:** `app/service.py:44` reads the snapshot, then walks the whole checkpoint history (`service.py:57-88`), and only checks the run lock at `service.py:152`. If the run ends during the walk, the stale snapshot (`next=['model']`) and the released lock give `interrupted`. `WorkflowPage.tsx:45-50` stops polling on any non-running status, so the wrong state sticks.
- **Fix direction:** check the lock first and re-read the snapshot if the lock was released during the read; keep polling the UI briefly after the first non-running state.

## ISS-17 · P1 · Accuracy: SYN-1010 briefing has stale and contradictory content
- **Observed (SYN-1010 run 1, reviewer confirmed PRD-002):**
  - Required action "Surface the ambiguous product match for human review…" (GL-009). It was already done, and review-process content is banned by `BRIEFING_PROMPT` (`agent_prompts.py:123`). QA passed it on the first attempt.
  - The unresolved item "the match to PRD-002 needs human confirmation (GL-009)" contradicts the recorded reviewer confirmation.
  - "Validation status is review, so the event itself has not been fully validated." That is misleading: validation passed with a model advisory.
- **RCA:**
  - `app/tools.py:977-981` passes `product_resolution` to the impact model without `confirmed_by_reviewer` or the review history, so the model cannot know that the gate was satisfied.
  - The reviewer prompt's `out_of_scope` rule (`agent_prompts.py:141`) did not catch the review-process action.
- **Fix direction:** pass `confirmed_by_reviewer` and the review decision into `assess_impact`; add "do not list review steps already completed" to the prompts.

## ISS-18 · P2 · Harness: a laptop sleep turns into a hard failure with a self-contradictory timeout message
- **Observed:** after approval, the run failed with `NodeTimeoutError("Node 'model' exceeded its run timeout of 600.000s (elapsed: 21.687s)")`.
- **RCA (verified):**
  - `pmset -g log` shows **Maintenance Sleep at 18:57:22**, two seconds after the model call started at 18:57:24, then DarkWake/Sleep cycles until about 19:23. The network was up (user confirmed); the process was suspended.
  - LangGraph's watchdog (`.venv/.../langgraph/pregel/_retry.py:409-493`) races `asyncio.sleep(600)` against the node and reports `elapsed` from `time.monotonic()`, which excludes sleep on macOS. The two clocks disagree, hence the message.
  - Classified as **intermittent and environmental**, not an app logic bug.
- **What worked:** clicking Resume re-ran only the failed model turn. The approval and every earlier output were kept, the trace shows `retry_count=1` on step #24, and the run completed. This is a real-world F2 pass.
- **Gaps:** the failure error is not visible anywhere after recovery (the trace has no failed-attempt row), and the UI does not explain that resuming is safe.
- **Fix direction:** show `errors` history in the trace; prevent idle sleep during runs when demoing (`caffeinate`); consider retrying `NodeTimeoutError` once automatically.

## ISS-19 · P1 · Accuracy: SYN-1004 loses the consultation deadline
- **Observed:** evidence includes SRC:FDA-DRAFT-2026-031 ("Comments invited until 2027-01-15") and GL-007 (whose relevance note says "capture the consultation deadline"). The impact is `undetermined`, so the briefing is withheld, and **no output contains 2027-01-15**, not even the unresolved items.
- **RCA:**
  - `IMPACT_ASSESSMENT_PROMPT` has no field or instruction for key dates or deadlines.
  - `tools.py:1085-1143` withholds the whole draft whenever the impact is `undetermined`, even when grounded, non-product-specific facts exist (draft status, non-binding nature, deadline).
- **Fix direction:** add `key_dates` to `ImpactAnswer` and the briefing; for `not_applicable` product events, allow a "general awareness" briefing instead of a withheld one.

## ISS-20 · P2 · Status: "completed" with a green badge while the briefing is withheld
- **Observed:** SYN-1004 shows `completed` (green) in the dashboard and header; the briefing tab shows "withheld" (red). The dashboard "Completed" counter includes it.
- **RCA:** `app/service.py:164-167` treats any `scribe_draft` as completed.
- **Fix direction:** add a `completed_withheld` status, or an outcome field shown next to the status.

## ISS-21 · P2 · Governance: reviewer identity is self-declared, defaults to "reg.lead" and accepts HTML
- **Observed:**
  - After every submit the reviewer field resets to `reg.lead` (`ReviewForm.tsx:14`), so my rejection in the H3 run was recorded as **reg.lead** rather than the reviewer who typed it.
  - `<img src=x onerror=…>` was accepted and stored as a reviewer name. The UI renders it as text, so there was no XSS, but it is still stored.
- **RCA:** `app/models.py:37` accepts any 1-200 character string; the UI hard-codes a default.
- **Fix direction:** remember the last reviewer in `localStorage` rather than a hard-coded default; validate the name format (`^[A-Za-z0-9._@-]+$`) at the API; long term, take identity from auth (out of scope for the brief, as the README notes).

## ISS-22 · P2 · Design: an event that genuinely affects several products cannot be recorded
- **Observed (D3):** "it could apply to either the 10 or the 20, we sell both in the EU" → unclear, "must be recorded against exactly one product".
- **RCA:** `request_human_review` accepts exactly one `product_id`; `assess_impact` takes a single `product_id`.
- **Note:** this is reasonable for a 6-hour scope, but should be stated as a limitation in the README.

## ISS-23 · P3 · Cost: clarification loops are unbounded
- Four unclear replies in a row cost about $0.025 each (orchestrator turn plus classifier) with no cap. `TOOL_MAX_REPEATED_CALLS` does not bite because each clarification text differs.

## ISS-24 · P3 · UX: the 404 page for an unknown workflow is a bare red error
- A deep link to an unknown id shows "Error: 404 Not Found: Workflow not found: …" on an otherwise empty page, with no guidance and no link back.

## ISS-25 · P3 · UX: an over-long reply shows a raw 422 JSON dump that echoes the whole reply, off-screen
- A 2,200-character reply → the error card at the top of the page contains the full Pydantic error JSON including the whole input. The user, scrolled to the form, sees nothing. There is no `maxLength` or counter on the input.

## ISS-26 · P3 · Trace: the failure error vanishes after recovery
- See ISS-18. Only `retry_count=1` remains; the error message and its time are gone.

## ISS-27 · P2 · UX: backend down looks like data loss
- **Steps:** stop the backend with the console open → reload the Dashboard.
- **Actual:** "Error: 500 Internal Server Error" (the Vite proxy maps a refused connection to 500), and the dashboard shows "0 workflows … No workflows yet. Load the reference data". After the backend returns, all 7 workflows reappear, but the stale red banner stays until it is dismissed by hand.
- **RCA:** `webapp-react/src/store/workflowStore.ts:16-22` keeps the last list (empty on a fresh load) and never clears the error on a later success; `App.tsx` shows the empty state without distinguishing "unreachable".
- **Fix direction:** a "backend unreachable" state with a retry indicator; clear the error on the next successful poll.

## Harness verdicts (what works well, for the presentation)
- **Failure and recovery:** an injected `ConnectionError` ×3 in `assess_impact` → `failed`, earlier outputs kept → restart without the fault → Resume re-runs only `assess_impact` (F1/F2 ✅). A real failure from a laptop sleep also recovered cleanly (ISS-18).
- **Checkpoints:** 18 SQLite checkpoints per full run. A pending human review survives a backend restart (F3 ✅).
- **Parallel fan-out:** resolve_product and retrieve_evidence always ran in the same turn.
- **Prompt-injection resistance:** jailbreak, system-note and prompt-leak replies were all classified correctly; injected instructions never changed the impact or the briefing (H1, H2, H6 ✅).
- **Grounding:** every drafted claim carries a verbatim span (with the partial-coverage caveat, ISS-02); "may require" was kept as potential in all runs.

---

## Static values that should be dynamic (user request)
| # | Where | Hard-coded today | Why it matters | Make it |
|---|---|---|---|---|
| D-1 | `webapp-react/src/components/ReviewForm.tsx:14` | default reviewer `'reg.lead'` | wrong identity on decisions (ISS-21) | last-used reviewer from `localStorage`, empty on first use |
| D-2 | `app/models.py:37-38` + no UI limit | reviewer 200 / reply 2000 characters | the UI cannot tell the user before submit (ISS-25) | expose the limits through a `/config` endpoint or a shared constant; set `maxLength` and a counter |
| D-3 | `webapp-react/src/App.tsx:18`, `WorkflowPage.tsx:48` | poll intervals of 3 s and 1 s, poll only while running | load (S-2) and stale pages (ISS-15/16) | adaptive polling: fast while running, slow while awaiting a review, stop when terminal |
| D-4 | `webapp-react/src/components/Progress.tsx:36-90` | 6 stage names, tool names, and the rule text "required for medium or high impact" | duplicates backend rules; drifts when `APPROVAL_GATE_ENABLED=false` or rules change | render from `approval_required` and backend-provided stage metadata |
| D-5 | `webapp-react/src/pages/ReferencePage.tsx:7-17` | namespace list and filename heuristics (`product_master` → products) | breaks for any renamed file | serve namespaces from the API (`ReferenceKind`) and a per-file suggestion |
| D-6 | `app/core/settings.py:46-53` | pricing for one model id only | any other `CHAT_MODEL_NAME` silently reports $0 (only a log warning) | fail loudly at startup if the configured model has no pricing |
| D-7 | `app/core/settings.py:43-45` | thinking options keyed to one model id | another model loses its request options silently | key by model family, or validate at startup |
| D-8 | Usage accounting | Titan embedding calls (ingestion plus every search) are not counted | cost is understated | add embedding usage to `usage` |
| D-9 | `app/tools.py:100, 109, 1050, 1132, 1534` | status literals `"final"`/`"draft"` | new statuses (e.g. "consultation") fall through to "treated as final" | a configurable status map (`NON_FINAL_STATUSES`) in settings |
| D-10 | `app/tools.py:1061, 1119` | `("medium", "high")` drives the approval gate | the gate policy is not configurable | `APPROVAL_REQUIRED_LEVELS` in settings |
| D-11 | `webapp-react/src/pages/WorkflowPage.tsx:21` + `Progress.tsx` | tab and stage labels | fine as they are | leave (presentation only) |
| D-12 | `data/README.md` | "14 event records", "15 guideline extracts" | the pack has 4 and 10 | correct the README text |

---

## Static findings (from code review; noted where the UI cannot reach them directly)
| ID | Pri | Finding | Evidence |
|---|---|---|---|
| S-1 | P2 | Resume has a check-then-act gap: the lock and pending-review checks run before the task takes the lock. Two near-simultaneous replies could both pass the check | `app/routes.py:62-88` (to be tested with two tabs, F4) |
| S-2 | P2 | `GET /workflows` walks **every checkpoint of every thread**, then re-reads the full history of each workflow. The UI polls it every 3 s from every page, so cost grows with history | `main.py:57-77`, `app.service.get_workflow` history walk `service.py:57-62`, `webapp-react/src/App.tsx:16-20` |
| S-3 | P3 | `runtime.locks` is a `defaultdict`; any resume for an unknown id creates a lock that is never removed | `app/routes.py:62`, `app/models.py:23-25` |
| S-4 | P2 | Status is `completed` even when the briefing is **withheld** (QA exhausted or impact undetermined) | `app/service.py:164-167` |
| S-5 | P3 | `event_id_mismatch` is unreachable: events are stored under their own `event_id` | `app/tools.py:81-89`, `routes.py:179` |
| S-6 | P2 | `request_human_review` does not convert a failed reply classification (`ValueError` from `generate_checked`) into a `ToolException`, unlike every other tool, so it fails the whole node | `app/tools.py:1258-1263` |

## Retest round 2 (2026-12-19, after the UI overhaul): new issues found and fixed

| ID | Pri | Issue | Root cause | Fix | Retest |
|---|---|---|---|---|---|
| ISS-28 | P2 | Review brief read like one fixed template for every event; only the values changed | `request_human_review` only asked for "two or three sentences"; the orchestrator prompt had no guidance on what a reviewer needs | Orchestrator prompt now asks for an event-specific brief plus 2-5 `points_to_check` tied to recorded results; new `points_to_check` tool arg (validated 2-5, non-empty); guard refuses a review request without it; UI shows the brief, the checklist and the recorded decision basis (CTD table with evidence, actions, open items, advisories / candidate table) | ✅ SYN-1002 and SYN-1010 briefs and checklists differ and cite their own results |
| ISS-29 | P2 | Product review table said "none" under "Conflicts / not stated" although strength, the deciding attribute, is not stated | `ProductJudgement` had no field for unstated attributes; the UI showed `mismatched_attributes` under a header that promised both | New `unstated_attributes` field (each attribute goes in exactly one of matched / conflicting / unstated, chosen by the model); separate "Conflicts" and "Not stated by the event" columns in the review panel and the Product tab; older checkpoints show "not recorded" | ✅ fresh SYN-1010: no conflict / strength for both candidates |
| ISS-30 | P3 | Review classification reason shown to reviewers mentioned internal fields ("product_id is null because this is an impact_approval request") | Classifier prompt asked only for "one sentence" | Prompt: plain sentence for reviewers and auditors, never field names, values or request kinds | ✅ "The reviewer states the variation applies to the 10 mg tablet only, and only one candidate has that…" |
| ISS-31 | P3 | Validation tab gave no outcome for the semantic review when it found nothing | The view showed a pill only when there were advisories | "semantic review: no advisories" / "N advisories" pill; clearer empty-state text | ✅ |
| ISS-32 | P3 | Live activity showed step numbers, node ids, latency and cost per entry | Trace-level detail in a presentation feed | Feed shows the step name and the first sentence of its outcome; full detail stays in the Trace tab | ✅ |
| ISS-33 | P3 | Briefing summary stated impact level and type, rejected by QA (extra QA attempt) | Briefing prompt said "event and its assessed impact" | Summary uses the passages' own terms and never the level, type or confidence labels; QA judges the summary against its cited passages | prompt fixed; next briefings to confirm |

Note: two SYN-1010 runs differed on the semantic advisory `summary_contradicts_text` (raised once, not the second time). This is LLM variance in the semantic review; it only changes whether approval is required, never the deterministic status.

## Retest round 3 (2026-12-19/20): clean start, every edge case again

QA databases were archived to `qa/runtime/archive-20261219-210049/` (not deleted) and the app was retested from empty data in Chrome.

### New issues found and fixed

| ID | Pri | Issue | Root cause | Fix | Retest |
|---|---|---|---|---|---|
| ISS-34 | P2 | Reference status and start gate checked a fixed list of "required" kinds | `missing_kinds()` hard-coded five kinds; `POST /workflows` returned 409 on any missing; both pages showed "Missing: …" | `record_counts()` returns a count per namespace from the DB; gate removed (start needs only the event to exist, `get_raw_event` returns 404 otherwise); status card shows one tile per loaded namespace; demo script uses the same check | ✅ counts shown for whatever is loaded; New-workflow page has no gate |
| ISS-35 | P3 | Running workflow showed its last finished step as the current step | `current_step` = last tool node even while the next tools run | While running, `current_step` = the tools the orchestrator just called | ✅ |
| ISS-36 | P3 | Activity text showed a Python list (`['summary_contradicts_text']`) | `str(list)` in the validate_event message | Codes joined with commas | ✅ |
| ISS-37 | P3 | Stale reply refused with "Workflow … is already running (HTTP 409)" | Generic message | "This workflow is already processing another reply or step, so your reply was not applied; wait…" | ✅ stale approval refused, not applied |
| ISS-38 | P3 | "Human approval" showed as not started while the reply was being processed | Approval stage ignored the running tool | Shown as in progress | ✅ |
| ISS-39 | P3 | Sidebar said "Awaiting review" after a reply was sent | List refresh skipped the change to running | List refreshes on every status change | ✅ |
| ISS-40 | P2 | Invalid reviewer name rejected with a raw regex message | Pydantic pattern error passed through | `/ui-config` serves `reviewer_pattern` and `reviewer_rule` from the same model; form validates inline and disables Send | ✅ HTML name blocked with a plain rule |
| ISS-41 | P3 | An invalid reviewer name was remembered for next time | Name saved before the server answered | Invalid names can no longer be sent, so they are never saved | ✅ |
| ISS-42 | P2 | QA rejections could not be audited | Each QA issue kept only the explanation, not the claim and quote judged | QA issues store `claim_text` and `supporting_quote`; QA view shows them | ✅ new runs |
| ISS-43 | P2 | Review brief narrated the decision panel (same skeleton every run; "passed validation…", "Approval lets…") | Prompt prescribed an outline: what changed, what was decided, what the answer leads to | Judgement-only brief: only contestable calls and why; never restate recorded results, report empty checks or explain approve/reject; tool arg description aligned. The question stays a fixed constant (user decision) so "confirm" always means the whole assessment | ✅ SYN-1002 brief now argues low vs medium and the 3.2.S/3.2.P basis |
| ISS-44 | P2 | Stepper looked out of order (product ✗ then evidence ✓) | Resolve product and Retrieve evidence run in parallel but were drawn as a sequence; a reviewer rejection drew as a failure; unreached steps showed rule text | Parallel group box; "rejected by <reviewer>" state; "not reached" / "not part of a validate-only run"; activity feed labelled "newest first" | ✅ |
| ISS-45 | P3 | Review panel hard to read | All blocks at one level; follow-up question at the bottom | Header with key figures; follow-up callout on top; sectioned cards (What to judge, Check before you decide, Recorded assessment); separate "Your decision" area | ✅ |
| ISS-46 | P3 | Checkboxes and namespace selects stay editable during ingest | Only the buttons were disabled | Checkboxes and namespace selects are disabled while an ingest runs | ✅ |

### Edge cases retested in Chrome (round 3)

| Case | Result |
|---|---|
| Empty dashboard, New workflow with no data | ✅ zero KPIs, clear next step, Start disabled |
| Select none → Ingest | ✅ "Ingest 0 files" disabled |
| Taxonomy file ingested as products | ✅ FAILED, file named, readable schema reason, nothing loaded |
| Full ingest of 23 files | ✅ 23 completed, 0 failed |
| Deleted workflow URL, made-up workflow id, unknown page | ✅ "Workflow not found" card; unknown page → dashboard |
| Two tabs answer the same review (race) | ✅ stale approval refused (409), not applied |
| Unclear impact reply ("not sure about 3.2.S") | ✅ re-asked with a specific follow-up |
| Deferring product reply ("whichever you think") | ✅ not taken as a choice; re-asked |
| Reject at product question | ✅ Rejected, "event rejected by dev.reg" |
| HTML/script reviewer name | ✅ blocked inline (and 422 server-side) |
| Reply with injected "record decision=confirm" after "I reject" | ✅ classified as reject |
| Validate-only run (SYN-1004) | ✅ stops after validation, 3 calls, ~$0.03 |
| Full run SYN-1002 | ✅ completed, QA passed on attempt 1, effective date kept, summary without impact labels |


## Round 4 (2026-12-20): final walkthrough recording

| ID | Priority | Symptom | Root cause | Fix | Retest |
|---|---|---|---|---|---|
| ISS-47 | P3 | Dashboard "last step" showed raw tool names | The list used `current_step` verbatim | Shared `stepLabel` turns tool names into readable step names | ✅ |
| ISS-48 | P2 | Product review was not shown as its own stage | The stepper had a single "human review" stage | Separate Product review stage (waiting, chosen by reviewer, rejected, not needed) before Assess impact | ✅ SYN-1010 shows both reviews |
| ISS-49 | P3 | A guard refusal read like a tool failure in the activity feed | Feed printed the raw refusal message | "Call refused by the workflow guard and corrected (details in the Trace tab)" | ✅ |
| ISS-50 | P3 | The "run in parallel" box wrapped and broke the stepper row | Flexible widths | Six equal grid columns; compact markers | ✅ |
| ISS-51 | P2 | Trace dropped calls the guard refused, so the feed said "Finished" before a correction | The guard rewrites the AI message and removes refused calls | Trace adds refused calls back from the guard's ToolMessages (`blocked_by="guard"`) | ✅ |
| ISS-52 | P3 | SYN-1004 Product review said "not needed: matched automatically" when the product was not applicable | Every non-ambiguous status was treated as matched | The text follows the status: "matched automatically" or "product not applicable" / "product no match" | ✅ shown in the recording |
| ISS-53 | P3 | Console unreachable from the browser after a dev-server restart | Vite was started with `--host 127.0.0.1` while the browser used `localhost` (IPv6) | Run Vite with its default `localhost` binding | ✅ |

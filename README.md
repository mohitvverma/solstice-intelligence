# Solstice Intelligence - RIA + Scribe workflow harness

A checkpointed LangGraph agent that takes a synthetic regulatory event through validation, product
resolution, evidence retrieval, impact assessment, human review and a quality-reviewed Scribe briefing.
An orchestrator model decides the next step from the results of six tools; each tool combines a model's
judgement (structured output) with deterministic checks in code, and a deterministic guard enforces the
workflow contract. Every intermediate result is checkpointed in SQLite, so a run survives a failure or a
restart and resumes from where it stopped. All data is synthetic.

## 1. Quick start

Needs Python 3.12 or later. There are two ways to run it:

- **Offline replay, no AWS account.** `LLM_REPLAY_MODE=replay` answers every model and embedding call
  from the recorded Bedrock responses in `samples/llm_replay/`. It covers loading the dataset and the
  SYN-1002 run, including the failure and recovery demonstration.
- **Live.** AWS credentials with Amazon Bedrock access to the models in `.env.example`.

Offline:

```bash
uv sync                        # or: python -m venv .venv && pip install -r requirements.txt
export LLM_REPLAY_MODE=replay
uvicorn main:app &             # API on http://127.0.0.1:8000
python seed_reference_data.py  # loads data/ through POST /ingestion/ingest
python demo_failure_recovery.py   # SYN-1002: injected failure, resume from the checkpoint, approval, briefing
```

In replay mode the approval reply must be the recorded one, `Approved, draft the briefing.`; any request
that was not recorded fails the step with a message that says so. Token and cost figures shown in replay
are those of the recorded run.

Live:

```bash
uv sync                        # or: python -m venv .venv && pip install -r requirements.txt
cp .env.example .env           # then fill in AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY
uvicorn main:app --reload      # API on http://127.0.0.1:8000, Swagger at /docs
```

Load the data and run a workflow from the command line:

```bash
python seed_reference_data.py  # sends every file under data/ to POST /ingestion/ingest (server must be running)
curl -X POST localhost:8000/workflows -H 'content-type: application/json' -d '{"event_id": "SYN-1002"}'
curl localhost:8000/workflows/<id>   # poll; status awaiting_human_review carries pending_review.review_id
curl -X POST localhost:8000/workflows/<id>/resume -H 'content-type: application/json' \
  -d '{"review_id": "<pending_review.review_id>", "reviewer": "reg.lead", "response": "Approved, draft the briefing."}'
python evaluate.py             # regression cases in samples/regression_cases.json against the running API
```

Nothing is loaded at startup; data enters only through the ingestion endpoint. Starting a workflow needs
only the event to be loaded (`404` otherwise).

## 2. Walkthrough

SYN-1002 is the primary case and SYN-1010 the one optional edge case (ambiguous strength, paused for human
review). The steps are described as done in the optional console (section 9); the same calls work with
`curl` as shown in the quick start.

| # | Action | Expected result |
|---|---|---|
| 1 | Dashboard, then **Load reference data**, then **Ingest 23 files** | `23 completed · 0 failed`; tiles show the record count of each loaded namespace (events 4, guidelines 10, products 4, registrations 6, source documents 6, taxonomy 1) |
| 2 | **New workflow**, choose **SYN-1002**, **Full assessment**, **Start workflow** | Validate event, then Resolve product and Retrieve evidence in the "run in parallel" group, then Assess impact; the run pauses at **Impact approval** |
| 3 | Read "What to judge" and "Check before you decide", enter a reviewer (for example `maria.reg`) and a reply such as `Mappings look right, approved, please draft the briefing.`, **Send reply and resume** | Status `completed`; the briefing shows every claim with its highlighted citation span; the tabs Briefing, Validation, Product, Evidence, Impact, Reviews & QA, Trace and Checkpoints are filled |
| 4 | New workflow, **SYN-1010**, Full assessment | The run pauses at **Product review**: NovaRelief 10 mg and 20 mg both fit, and "Not stated by the event" shows `strength` |
| 5 | Reply `It is the 20 mg tablet.` | Product review shows "PRD-002 chosen by ..."; the run pauses again at **Impact approval** |
| 6 | Reply `Approved, please draft.` | Status `completed` |
| 7 | Restart the API with `FAULT_INJECTION_NODE=assess_impact FAULT_INJECTION_FAILURES=3`, start SYN-1002 | Status `failed`; validation, product and evidence stay recorded |
| 8 | Restart the API without those variables, click **Resume from the last checkpoint**, approve | Only the failed step runs again; status `completed`; the page shows "Recovered from 1 earlier failure(s)" and the Trace tab lists the earlier error |

### Recorded run results

The results of the final recorded run of every scenario are in [qa/TEST_PLAN.md](qa/TEST_PLAN.md#final-walkthrough-run).

## 3. Scope against the brief

| Brief | In this submission |
|---|---|
| Primary event SYN-1002 | Validation, product resolution, evidence retrieval, impact assessment, Scribe briefing and QA |
| One optional edge case | SYN-1010: ambiguous NovaRelief strength, paused for human review |
| Harness | Typed shared state, six tools with contracts, orchestrator and guard, SQLite checkpoints, trace, injected failure and resume |
| Interface | FastAPI: `POST /workflows`, `GET /workflows/{id}`, `POST /workflows/{id}/resume` |
| Mocked model adapter | `LLM_REPLAY_MODE=replay` (recorded Bedrock responses) |

Everything else in the repository goes beyond what the brief asks for and is not needed to assess the
submission: the web console, the ingestion API, embedding search, and runs of SYN-1003 and SYN-1004. It
is described in [section 9](#9-beyond-the-brief).

## 4. High-level design

### 4.1 System context

```mermaid
flowchart LR
  R([Regulatory reviewer]) -->|browser| UI[React console<br/>webapp-react]
  UI -->|/api proxy| API[FastAPI<br/>main.py, app/routes.py]
  S([seed_reference_data.py<br/>evaluate.py]) --> API
  API --> RT[Workflow runtime<br/>LangGraph StateGraph]
  API --> ING[Ingestion<br/>app/core/ingestion]
  ING --> REF[(SQLite reference store<br/>records + FTS5 + embeddings)]
  RT --> REF
  RT --> CP[(SQLite checkpoints<br/>AsyncSqliteSaver)]
  RT -->|chat, structured output| LLM[Amazon Bedrock<br/>Claude Sonnet 5.5]
  ING -->|embeddings| EMB[Amazon Bedrock<br/>Titan text embeddings v2]
  RT -->|query embeddings| EMB
```

| Component | Responsibility |
|---|---|
| React console | Load data, start runs, watch live progress, answer reviews, resume failures, inspect results, trace and checkpoints. Reads limits and namespaces from `GET /ui-config`. |
| FastAPI | Start and resume workflows in background tasks; derive workflow views from checkpoints; ingestion endpoint. |
| Workflow runtime | `StateGraph` with an orchestrator model node, a deterministic guard and a `ToolNode` with six tools. |
| Reference store | System of record for events, products, registrations, guidelines, taxonomy and source documents; hybrid search index. |
| Checkpoints | The only workflow record; status, trace, timings and usage are derived from it. |
| Bedrock | `CHAT_MODEL_NAME` for the orchestrator, tool judgements and QA review; `REVIEW_MODEL_NAME` for the event semantic review and reviewer-reply classification (the same model by default); Titan for embeddings. |

### 4.2 End-to-end process

```mermaid
flowchart TD
  I[Ingest reference data<br/>POST /ingestion/ingest] --> ST[Start workflow<br/>POST /workflows]
  ST --> V[validate_event<br/>rule checks + semantic review]
  V -->|failed| REJ([rejected])
  V -->|validate_only| DONE1([completed])
  V --> P[resolve_product]
  V --> E[retrieve_evidence]
  P --> J{product ambiguous?}
  J -->|yes| PR[[Product review<br/>request_human_review]]
  PR -->|deny| REJ
  PR -->|candidate chosen| P2[resolve_product<br/>with the reviewer's choice]
  J -->|no| A
  P2 --> A
  E --> A[assess_impact]
  A -->|undetermined| WH([withheld])
  A --> K{approval required?}
  K -->|yes| AP[[Impact approval<br/>request_human_review]]
  AP -->|deny| REJ
  AP -->|approve| W
  K -->|no| W[write_briefing<br/>draft + code checks + QA review]
  W -->|QA passed| DONE([completed])
  W -->|QA failed after MAX_QA_REGENERATIONS| WH
```

`resolve_product` and `retrieve_evidence` do not depend on each other; the orchestrator calls them in one
turn and `ToolNode` runs them concurrently. They write different state keys, and their tool messages
merge through the `add_messages` reducer. The guard refuses a batch that would write the same key twice
or that includes the pausing review tool.

### 4.3 Failure and recovery

```mermaid
sequenceDiagram
  participant API as FastAPI
  participant G as Graph
  participant T as assess_impact
  participant C as Checkpoints
  API->>G: start SYN-1002 (fault injection on assess_impact)
  G->>C: validation, product, evidence checkpointed
  G->>T: call
  T--xG: ConnectionError (injected)
  G->>T: ToolRetryMiddleware retries (TOOL_RETRY_MAX_RETRIES)
  T--xG: still failing
  G->>C: node error recorded; status failed
  Note over API,C: restart the server without fault injection
  API->>G: POST /resume (no body) -> ainvoke(None)
  G->>T: only the failed step runs again
  T-->>G: impact assessment recorded
  G->>C: completed outputs kept; earlier error listed in recovered_errors
```

Transient model errors are retried by `ModelRetryMiddleware`; a node that exceeds `NODE_TIMEOUT_SECONDS`
is retried by a LangGraph `RetryPolicy` up to `NODE_TIMEOUT_RETRY_ATTEMPTS`.

### 4.4 Deterministic versus LLM

| Concern | Deterministic (code) | LLM (structured output, checked in code) |
|---|---|---|
| Validation | Required fields, identity, provenance, status, dates, extraction confidence, source document; these alone set the status | Semantic review: advisories only, which require approval but never change the status |
| Product | Candidate search, answer checked against the catalogue, low confidence becomes ambiguous | Per-candidate judgement (matched, conflicting, unstated attributes) and registration scope |
| Evidence | Eligibility by authority, status, effective date, supersession; hybrid ranking; ID and passage-limit checks | Passage selection |
| Impact | Taxonomy codes, recorded evidence only, non-final never confirmed, approval rule | Level, type, domains, CTD mapping, rationale |
| Briefing | Every claim cites recorded evidence and quotes it verbatim (3-30 words); spans stored | Draft and claim-by-claim QA review |
| Control | Guard, human gates, retries, timeouts, checkpoints | Orchestrator's next step and queries; review brief and checks; reviewer intent |

### 4.5 Design decisions and trade-offs

| Decision | Why | Cost |
|---|---|---|
| Orchestrator model plus deterministic guard, instead of a fixed graph | Adapts to the event (re-asks, clarifications, two optional reviews) while code enforces order, gates and argument integrity | The orchestrator re-reads the conversation each turn; it is a large share of run cost |
| Model judgement always paired with a code check and a re-ask (`generate_checked`) | Structured answers that reference only real catalogue and corpus IDs | Extra calls when an answer is rejected |
| Status, trace and usage derived from checkpoints | One source of truth; nothing in the graph writes trace rows | Derivation work on every read |
| Semantic findings as advisories, not status | Rule-based status stays reproducible; model findings still force human approval | Run-to-run variance in whether approval is needed |
| Fixed review questions with model-written briefs | "Confirm" has one meaning for the classifier and the audit trail | Less natural phrasing of the question |
| Parallel product resolution and retrieval | Independent work runs concurrently in one `ToolNode` step | The guard must refuse batches that would write the same key twice |

## 5. State and node responsibilities

One typed state (`app/state_schema.py`) is shared by every step; each key has one writer.

| Key | Written by | Reducer |
|---|---|---|
| `messages` | model, guard, tools | `add_messages` |
| `workflow_id`, `event_id`, `run_mode` | start request | replace |
| `validation` | `validate_event` | replace |
| `product_resolution` | `resolve_product` | replace |
| `guideline_retrieval` | `retrieve_evidence` | replace |
| `impact_assessment` | `assess_impact` | replace |
| `reviews` | `request_human_review` | `operator.add` |
| `qa_rejections` | `write_briefing` | `operator.add` |
| `scribe_draft` | `write_briefing` (or `assess_impact` when undetermined) | replace |

| Step (tool) | Responsibility |
|---|---|
| `validate_event` | Rule checks set the status; an optional model review adds advisories |
| `resolve_product` | Selects one product or reports ambiguity; scopes registrations to the event's authority |
| `retrieve_evidence` | Eligible guidelines, hybrid search, chosen passages with stable IDs and verbatim excerpts |
| `assess_impact` | Level, type, domains, CTD sections with evidence IDs; decides whether approval is needed |
| `request_human_review` | Pauses for a product choice or an impact approval and records the decision |
| `write_briefing` | Scribe draft from the recorded evidence, citation checks in code, QA review |

Graph internals, guard rules, tool contracts, API reference, configuration and the security notes are in
[docs/DESIGN.md](docs/DESIGN.md).

## 6. Testing and QA

- [qa/GOAL.md](qa/GOAL.md): QA goal, ground rules and exit criteria.
- [qa/TEST_PLAN.md](qa/TEST_PLAN.md): test cases and results.
- [qa/ISSUES.md](qa/ISSUES.md): every issue found, ranked, with root cause, fix and retest result.
- `pytest tests/`: API tests (health, empty store, ingestion failures, path and host refusal, empty and duplicate requests, idempotent ingestion, unknown event and workflow, reviewer rule). They run in replay mode with temporary databases, need no AWS access and start no workflow. `uv sync` installs pytest; with the pip route, run `pip install pytest` first.
- `python evaluate.py`: regression cases from `samples/regression_cases.json` against the running API.
- `python demo_failure_recovery.py`: scripted failure and recovery, in process, against the
  checkpoint database; runs offline with `LLM_REPLAY_MODE=replay`. It starts SYN-1002 with `assess_impact` failing `TOOL_RETRY_MAX_RETRIES + 1`
  times; the node fails with validation, product and evidence kept; a new runtime without the fault
  resumes from the last checkpoint and approves with the `review_id`; it prints each tool step and its
  retry count.

## 7. Deliverables checklist

| Brief, section 7 | Where |
|---|---|
| Runnable source code and concise README with setup and run instructions | This repository; [Quick start](#1-quick-start) |
| One architecture sketch and a short explanation of state, node responsibilities and design choices | [High-level design](#4-high-level-design), [State and node responsibilities](#5-state-and-node-responsibilities), [docs/DESIGN.md](docs/DESIGN.md) |
| End-to-end run for SYN-1002 with sample JSON outputs and evidence references | `samples/SYN-1002_failure_recovery_run.json` (full workflow view: validation, product, evidence IDs with verbatim excerpts, impact with CTD mappings, review, cited briefing); [Walkthrough](#2-walkthrough) |
| One test or scripted demonstration for failure and checkpoint recovery | `demo_failure_recovery.py`; walkthrough steps 7-8; [Failure and recovery](#43-failure-and-recovery) |
| A short note listing assumptions, limitations and what you would improve next | [Section 8](#8-assumptions-limitations-and-next-steps) |

## 8. Assumptions, limitations and next steps

Assumptions and limitations:

- The extraction-confidence threshold (0.85) and product-match minimum (0.75) are assumptions; the brief
  gives none.
- The orchestrator model accounts for a large share of each run's cost, because it re-reads the
  conversation every turn. This buys an adaptive workflow guarded by code; a fixed graph would be cheaper.
- An event about several products is not supported; resolution selects at most one product.
- The semantic review is a model judgement and can differ between runs of the same event; it only decides
  whether approval is required, never the rule-based status.
- QA proves every quote exists verbatim in a recorded passage; the model review of meaning can still miss a
  subtle overstatement. Rejections keep the claim and quote that were judged, so they can be audited.
- A tool step's `started_at` and `ended_at` are its own measured times and `retry_count` counts its failed
  attempts, including retries inside one run. Model turns still use the times of the surrounding
  checkpoints, and retries of a model call are not counted.
- `resolve_product` and `retrieve_evidence` run concurrently inside one `ToolNode` step, not as separate
  graph branches, and only when the orchestrator requests both in one turn. If one of them fails, the step
  fails as a whole and both run again on resume.
- Product identity is a model judgement checked in code against the catalogue (exact comparison of brand,
  ingredient, strength and dosage form, ignoring case); a differently formatted strength such as `20mg`
  would need normalising first. The confidence is the model's own and is not calibrated.
- Replay mode covers the recorded SYN-1002 run only; other events and other reviewer replies need live
  Bedrock access, or a new recording made with `LLM_REPLAY_MODE=record`.
- Evidence selection is capped at `RETRIEVAL_MAX_PASSAGES` guideline passages. Fewer than
  `RETRIEVAL_MIN_PASSAGES` is allowed when fewer are relevant, and is recorded as `below_minimum`.
- Embedding token usage is not included in the reported cost.
- A laptop going to sleep mid-run can trigger a node timeout; `NODE_TIMEOUT_RETRY_ATTEMPTS` retries it and
  resume recovers the rest. For long demos keep the machine awake (`caffeinate -i` on macOS).
- There is no authentication: the reviewer's identity is self-declared (validated against
  `reviewer_pattern`). A deployment would take it from an authenticated principal with a reviewer role.

What I would improve next:

- Count retries of model calls in the trace as well; today only tool steps report their failed attempts.
- Stream progress over server-sent events instead of polling.
- Calibrate thresholds on more labelled events and extend the regression cases to every scenario.
- Track embedding usage and cost; add authentication and role-based reviewers.

## 9. Beyond the brief

None of this is required by the brief.

### 9.1 Further scenarios

| # | Action | Expected result |
|---|---|---|
| 1 | New workflow, **SYN-1003**, Full assessment, approve when asked | A second event type: an FDA safety communication assessed against the PV and clinical CTD sections |
| 2 | New workflow, **SYN-1004**, **Validate only** | Stops after validation; the other stages say "not part of a validate-only run" |
| 3 | Edge replies at any review: `whichever you think` | Not taken as a decision; the question is asked again with a clarification |
| 4 | Edge reply: `I reject this` | Status `rejected`; the stage shows who rejected it |

### 9.2 Web console, screenshots and video

An optional React console (`webapp-react/`) drives the same API. Setup, screenshots and the walkthrough
video are described in [docs/DESIGN.md](docs/DESIGN.md#web-console).

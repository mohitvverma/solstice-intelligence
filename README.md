# Solstice Intelligence - RIA + Scribe workflow harness

A checkpointed LangGraph agent that takes a synthetic regulatory event through validation, product
resolution, evidence retrieval, impact assessment, human review and a quality-reviewed Scribe briefing.
An orchestrator model decides the next step from the results of six tools; each tool combines a model's
judgement (structured output) with deterministic checks in code, and a deterministic guard enforces the
workflow contract. Every intermediate result is checkpointed in SQLite, so a run survives a failure or a
restart and resumes from where it stopped. All data is synthetic.

## 1. Quick start

Needs Python 3.12 or later and AWS credentials with Amazon Bedrock access to the chat and embedding
models in `.env.example`; every run calls Bedrock, and there is no offline mode.

```bash
uv sync                        # or: python -m venv .venv && pip install -r requirements.txt
cp .env.example .env           # then fill in AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY
uvicorn main:app --reload      # API on http://127.0.0.1:8000, Swagger at /docs
```

Web console (`webapp-react/`, Vite + React + TypeScript + Tailwind + zustand):

```bash
cd webapp-react && npm install
BACKEND_URL=http://localhost:8000 npm run dev    # http://localhost:3000; /api is proxied to the backend
npm run build                                    # type-check and production build
```

Load the data and run a workflow, either in the console (section 2) or from the command line:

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

The order a reviewer would follow in the console, starting from empty databases.

| # | Action | Expected result |
|---|---|---|
| 1 | Dashboard, then **Load reference data**, then **Ingest 23 files** | `23 completed · 0 failed`; tiles show the record count of each loaded namespace (events 4, guidelines 10, products 4, registrations 6, source documents 6, taxonomy 1) |
| 2 | **New workflow**, choose **SYN-1002**, **Full assessment**, **Start workflow** | Validate event, then Resolve product and Retrieve evidence in the "run in parallel" group, then Assess impact; the run pauses at **Impact approval** |
| 3 | Read "What to judge" and "Check before you decide", enter a reviewer (for example `maria.reg`) and a reply such as `Mappings look right, approved, please draft the briefing.`, **Send reply and resume** | Status `completed`; the briefing shows every claim with its highlighted citation span; the tabs Briefing, Validation, Product, Evidence, Impact, Reviews & QA, Trace and Checkpoints are filled |
| 4 | New workflow, **SYN-1010**, Full assessment | The run pauses at **Product review**: NovaRelief 10 mg and 20 mg both fit, and "Not stated by the event" shows `strength` |
| 5 | Reply `It is the 20 mg tablet.` | Product review shows "PRD-002 chosen by ..."; the run pauses again at **Impact approval** |
| 6 | Reply `Approved, please draft.` | Status `completed` |
| 7 | New workflow, **SYN-1003**, Full assessment, approve when asked | A second event type: an FDA safety communication assessed against the PV and clinical CTD sections |
| 8 | New workflow, **SYN-1004**, **Validate only** | Stops after validation; the other stages say "not part of a validate-only run" |
| 9 | Edge replies at any review: `whichever you think` | Not taken as a decision; the question is asked again with a clarification |
| 10 | Edge reply: `I reject this` | Status `rejected`; the stage shows who rejected it |
| 11 | Restart the API with `FAULT_INJECTION_NODE=assess_impact FAULT_INJECTION_FAILURES=3`, start SYN-1002 | Status `failed`; validation, product and evidence stay recorded |
| 12 | Restart the API without those variables, click **Resume from the last checkpoint**, approve | Only the failed step runs again; status `completed`; the page shows "Recovered from 1 earlier failure(s)" and the Trace tab lists the earlier error |

### Recorded run results

The results of the final recorded run of every scenario are in [qa/TEST_PLAN.md](qa/TEST_PLAN.md#final-walkthrough-run).

## 3. Screenshots and video

| Reference data | New workflow |
|---|---|
| ![Reference data](docs/images/reference-data.jpg) | ![New workflow](docs/images/new-workflow.jpg) |
| **Parallel steps running** | **Product review (SYN-1010)** |
| ![Parallel steps](docs/images/run-parallel.jpg) | ![Product review](docs/images/product-review.jpeg) |
| **Completed, cited briefing (SYN-1002)** | |
| ![Completed briefing](docs/images/completed-briefing.jpeg) | |

The walkthrough video (`solstice-walkthrough.mov`) is supplied separately with the submission. It opens with slides ([docs/video/slides.html](docs/video/slides.html)) that introduce ingestion and each scenario, then runs every scenario live and opens each result tab.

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

### 4.4 Workflow status model

```mermaid
stateDiagram-v2
  [*] --> running
  running --> awaiting_human_review: interrupt
  awaiting_human_review --> running: reply with the open review_id
  running --> failed: node error after retries
  failed --> running: resume
  running --> interrupted: stopped between steps
  interrupted --> running: resume
  running --> rejected: validation failed or reviewer denied
  running --> withheld: impact undetermined or QA could not verify
  running --> completed: briefing passed QA, or validate-only finished
  running --> incomplete: stopped without an outcome
  rejected --> [*]
  withheld --> [*]
  completed --> [*]
  incomplete --> [*]
```

### 4.5 Deterministic versus LLM

| Concern | Deterministic (code) | LLM (structured output, checked in code) |
|---|---|---|
| Validation | Required fields, identity, provenance, status, dates, extraction confidence, source document; these alone set the status | Semantic review: advisories only, which require approval but never change the status |
| Product | Candidate search, answer checked against the catalogue, low confidence becomes ambiguous | Per-candidate judgement (matched, conflicting, unstated attributes) and registration scope |
| Evidence | Eligibility by authority, status, effective date, supersession; hybrid ranking; ID and passage-limit checks | Passage selection |
| Impact | Taxonomy codes, recorded evidence only, non-final never confirmed, approval rule | Level, type, domains, CTD mapping, rationale |
| Briefing | Every claim cites recorded evidence and quotes it verbatim (3-30 words); spans stored | Draft and claim-by-claim QA review |
| Control | Guard, human gates, retries, timeouts, checkpoints | Orchestrator's next step and queries; review brief and checks; reviewer intent |

### 4.6 Data stores

| Store | Contents | Access |
|---|---|---|
| `reference_records` (SQLite) | Validated JSON per record, keyed by kind and record ID | Fixed parameterised queries; no text-to-SQL |
| `search_fts` (SQLite FTS5) and embeddings | Guidelines, products, CTD sections, events | Hybrid: BM25 and Titan cosine, combined with `HYBRID_ALPHA`, limited to the caller's candidate IDs |
| Checkpoints (SQLite) | Graph state after every step, pending interrupts, task errors | LangGraph `AsyncSqliteSaver` |

Registrations and source documents are looked up by exact key, never by similarity.

### 4.7 Design decisions and trade-offs

| Decision | Why | Cost |
|---|---|---|
| Orchestrator model plus deterministic guard, instead of a fixed graph | Adapts to the event (re-asks, clarifications, two optional reviews) while code enforces order, gates and argument integrity | The orchestrator re-reads the conversation each turn; it is a large share of run cost |
| Model judgement always paired with a code check and a re-ask (`generate_checked`) | Structured answers that reference only real catalogue and corpus IDs | Extra calls when an answer is rejected |
| Status, trace and usage derived from checkpoints | One source of truth; nothing in the graph writes trace rows | Derivation work on every read |
| Semantic findings as advisories, not status | Rule-based status stays reproducible; model findings still force human approval | Run-to-run variance in whether approval is needed |
| Fixed review questions with model-written briefs | "Confirm" has one meaning for the classifier and the audit trail | Less natural phrasing of the question |
| Parallel product resolution and retrieval | Independent work runs concurrently in one `ToolNode` step | The guard must refuse batches that would write the same key twice |

### 4.8 Security posture

- Prompt injection: Event text and reviewer replies are passed to models as data; prompts state they
  are never instructions.
- Reviewer input: `reviewer` must match `^[A-Za-z0-9][A-Za-z0-9 ._@'-]*$` and is limited in length;
  the console checks the same pattern from `/ui-config`. Replies are limited to 2000 characters.
- Stale or concurrent replies: Every review has a `review_id`; replies for another review, or while
  the workflow is running, are refused with `409` and never applied.
- Ingestion: Local paths must be inside `INGESTION_DATA_DIR`; remote URLs only from
  `INGESTION_ALLOWED_HOSTS` (empty by default), never a host that resolves to a non-public address, and redirects are not followed; at most `INGESTION_MAX_FILES` per call; URLs are logged
  without their query string.
- Secrets: AWS keys come from the environment or `.env`, which is git-ignored; startup fails if they
  are empty.
- Not in scope: Authentication and roles: reviewer identity is self-declared.

## 5. Low-level design

### 5.1 Module map

| File | Holds |
|---|---|
| `main.py` | FastAPI app, lifespan (reference store and workflow runtime), read endpoints: `/health`, `/reference`, `/ui-config`, `/workflows`, `/workflows/{id}`, `/history`, `/artifacts` |
| `app/routes.py` | `POST /workflows` (start) and `POST /workflows/{id}/resume` |
| `app/service.py` | `run_workflow` (per-workflow lock, background run), `get_workflow` (status, trace, usage, pending review derived from checkpoints), `open_workflow_runtime` |
| `app/graphs.py` | `guard` and `create_graph`: model node, guard node, `ToolNode`, middleware, timeout and retry policies |
| `app/tools.py` | The six tools and `ALL_TOOLS` |
| `app/helper.py` | `generate_checked`: structured output, a code check, and a re-ask with the problems |
| `app/models.py` | `WorkflowDependencies`, `WorkflowRuntime`, request bodies (`StartWorkflowRequest`, `HumanReply`) and structured-output schemas |
| `app/state_schema.py` | `WorkflowState` and the typed shape of every recorded result (`ValidationResult`, `ProductResolution`, `GuidelineRetrieval`, `ImpactAssessment`, `ReviewDecision`, `ScribeDraft`) |
| `app/utils.py` | `FaultInjector` |
| `app/prompts/agent_prompts.py` | Every prompt and the fixed review questions |
| `app/core/settings.py` | `config_settings` (pydantic-settings) and its startup validation |
| `app/core/llm.py` | Bedrock chat and embedding models; system message with a cache point |
| `app/core/token_handler.py` | `UsageTotals` (tokens and cost from response metadata) |
| `app/core/db/` | `ReferenceDataStore` (records, `record_counts`, typed readers) and record models |
| `app/core/vector_db/` | Hybrid search: SQLite FTS5 BM25 plus embedding cosine |
| `app/core/ingestion/` | `POST /ingestion/ingest`, `GET /ingestion/files`, request and response models |
| `seed_reference_data.py`, `evaluate.py`, `demo_failure_recovery.py` | Load the dataset through the API; regression cases against the API; scripted failure and recovery |
| `webapp-react/` | The console |

### 5.2 Graph internals

```mermaid
flowchart LR
  START --> model
  model -->|tools_condition: tool calls| guard
  model -->|tools_condition: none| END
  guard -->|"Command(goto=tools)"| tools
  guard -->|"Command(goto=model): all calls refused"| model
  tools --> model
```

- model: calls `CHAT_MODEL_NAME` with `ORCHESTRATOR_PROMPT` and all tools bound, wrapped by
  `ModelRetryMiddleware` (retries `ConnectionError`, `TimeoutError`, botocore connection and read-timeout
  errors, `MODEL_RETRY_MAX_RETRIES` times).
- tools: `ToolNode(ALL_TOOLS, handle_tool_errors=False)` whose `awrap_tool_call` composes
  `ToolErrorMiddleware` around `ToolRetryMiddleware` (same transient errors, `TOOL_RETRY_MAX_RETRIES`).
  `ToolErrorMiddleware` turns a `ToolException` or `ToolInvocationError` into an error `ToolMessage` the
  model can act on; any other exception fails the node.
- Node defaults: `TimeoutPolicy(run_timeout=NODE_TIMEOUT_SECONDS)` and
  `RetryPolicy(retry_on=NodeTimeoutError, max_attempts=NODE_TIMEOUT_RETRY_ATTEMPTS)`.
- Run config: `recursion_limit=GRAPH_RECURSION_LIMIT`; dependencies passed as `context`
  (`WorkflowDependencies`: reference store and fault injector).

**Guard rules.** `finished` is true when validation failed, the run is validate-only, a reviewer denied, a
briefing is recorded, or a review kind has more than `MAX_REVIEW_CLARIFICATIONS` unclear replies without a
decision. For each tool call, the first matching rule refuses it:

| # | Refused when |
|---|---|
| 1 | The tool name is unknown |
| 2 | The workflow is finished |
| 3 | More than one call in the turn and the batch includes `request_human_review` or the same tool twice |
| 4 | The same tool with the same arguments was already called `TOOL_MAX_REPEATED_CALLS` times |
| 5 | `event_id` is not the event under assessment |
| 6 | Any tool before `validate_event`; `validate_event` a second time |
| 7 | `resolve_product` after the impact assessment; after a reviewer decision unless passing exactly the reviewer's `product_id` once; with a `reviewer_product_id` when no reviewer chose; a second time otherwise |
| 8 | `retrieve_evidence` a second time |
| 9 | `request_human_review` without `points_to_check` |
| 10 | Product review when the resolution is not ambiguous, already decided, or `candidate_product_ids` differ from the viable candidates |
| 11 | Impact approval when no assessment needs approval, or it is already decided |
| 12 | `assess_impact` when already recorded, product or evidence missing, product ambiguous, or arguments differ from the recorded validation status, advisory codes, product status and ID, reviewer confirmation, in-scope registrations and evidence IDs |
| 13 | `write_briefing` without an assessment, before a required approval, or with arguments different from the recorded evidence IDs, level, type, CTD sections and unresolved items |

A refusal rewrites the model message without the refused calls and appends an error `ToolMessage` per
refused call (`metadata.blocked_by = "guard"`). The trace restores the refused calls on the model turn.

### 5.3 State (`WorkflowState`)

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

### 5.4 Tool contracts

Every tool returns `Command(update=...)` with a `ToolMessage` whose content is
`{success, message, data, metadata}`; `metadata` carries the tool, thread, execution time, token usage and
whether the workflow is finished. Each tool first calls `fault_injector.maybe_fail(<tool>)`.

| Tool | Arguments | Model schema | Checks in code | Records |
|---|---|---|---|---|
| `validate_event` | `event_id` | `EventReview` (findings: `EventFinding`) | Flags: `missing_required_field`, `event_id_mismatch`, `missing_provenance` (error); `unrecognized_status`, `effective_date_missing`, `low_extraction_confidence` (warning); `effective_date_before_publication`, `confidence_out_of_range` (error); `effective_date_absent_for_draft`, `source_document_not_found` (info). Status: any error is `failed`, any warning is `review`, else `passed`. The semantic review runs only when no error; its findings become `advisories`. | `validation` with `status`, `flags`, `advisories`, `review_required` |
| `resolve_product` | `event_id`, `reviewer_product_id` | `ProductResolutionAnswer` (`ProductJudgement` with matched, conflicting and unstated attributes; `RegistrationScopeJudgement`) | Judged IDs must be candidates; a match below `PRODUCT_MATCH_MIN_CONFIDENCE` without a reviewer becomes `ambiguous` | `product_resolution` with status, selected product, candidates and dispositions, registrations and scope |
| `retrieve_evidence` | `event_id`, `queries` | `EvidenceSelection` (`PassageChoice`) | Eligibility: authority, final status for a final event, effective date, supersession; hybrid search over eligible IDs; chosen IDs must be candidates, at most `RETRIEVAL_MAX_PASSAGES`; the source document `SRC:` is offered as an extra candidate outside that limit; the event record `EVT:` is always added | `guideline_retrieval` with items (ID, verbatim excerpt) and exclusions |
| `assess_impact` | `event_id`, validation status and advisory codes, product status, ID and reviewer confirmation, registration IDs, evidence IDs | `ImpactAnswer` (`CtdMapping`) | CTD codes from the taxonomy; only recorded evidence; non-final never `confirmed`; no medium or high without a registration in scope. `approval_required = APPROVAL_GATE_ENABLED and not withheld and (level in APPROVAL_REQUIRED_LEVELS or validation review or advisories)`. Undetermined impact records a withheld draft. | `impact_assessment` |
| `request_human_review` | `kind`, `event_id`, `summary`, `points_to_check` (2-5), `candidate_product_ids`, `clarification` | `ReviewVerdict` | Request carries `review_id` (the tool call id) and the fixed question; `interrupt(request)`; a reply whose `review_id` differs re-pauses; a product choice must be a candidate | `reviews += {review_id, kind, decision, reviewer, response, product_id, reason, decided_at}` |
| `write_briefing` | `event_id`, `evidence_ids`, level, type, `ctd_sections`, `unresolved_items` | `BriefingAnswer` (`Claim`), then `BriefingReview` (`ClaimReview`) | Each claim cites recorded evidence and quotes 3-30 words verbatim from one of them; the review judges claims `SUM`, `S1..`, `A1..`; rewritten up to `MAX_QA_REGENERATIONS` times | `scribe_draft` (`drafted` with citation spans, or `withheld`); `qa_rejections` with `claim_text` and `supporting_quote` per issue |

`generate_checked` (`app/helper.py`) calls the model with `with_structured_output(json_schema)`, runs the
check, and re-asks with the previous answer and its problems up to `LLM_CORRECTION_ATTEMPTS` times; then
it raises.

### 5.5 Review mechanics

```mermaid
sequenceDiagram
  participant T as request_human_review
  participant API as resume route
  T->>T: request.review_id = tool_call_id
  T->>T: reply = interrupt(request)
  API->>API: 409 if running / not waiting / review_id differs
  API->>T: Command(resume={review_id, reviewer, response})
  loop while reply.review_id != request.review_id
    T->>T: reply = interrupt(request)
  end
  T->>T: ReviewVerdict (review_id excluded from the model payload)
```

`run_workflow` drops a `Command` resume when no interrupt is open (another reply settled it). For
checkpoints without a `review_id`, `get_workflow` falls back to the last `request_human_review` call id.

### 5.6 Workflow view derivation (`get_workflow`)

- **Status**, in order: lock held, `running`; a task error, `failed`; an interrupt, `awaiting_human_review`;
  next nodes pending, `interrupted`; validation failed or a deny, `rejected`; withheld draft, `withheld`;
  a draft or a finished validate-only run, `completed`; otherwise `incomplete`.
- Trace: one row per model message and tool message, with node, kind, status (`rejected` for error tool
  messages), `started_at` and `ended_at` from the surrounding checkpoints, `retry_count` from failed tasks
  in the history, references (evidence, product and registration IDs, or requested tools), latency, token
  usage and cost. A model turn's requested tools include calls the guard refused, read from the
  `blocked_by: guard` tool messages that follow it.
- current_step: while running, the tools the orchestrator just requested; otherwise the last tool step.
- recovered_errors: task errors in earlier checkpoints, not the current one.
- pending_review: the first interrupt value with its `review_id`, hidden while running or failed.

### 5.7 API reference

| Method and path | Body | Success | Errors |
|---|---|---|---|
| `POST /ingestion/ingest` | `IngestionRequestDto` or a list: `pre_signed_url`, `file_type` (`json`, `csv`, `txt`), `namespace_name` | 200, one result per file: `status` (`COMPLETED`/`FAILED`), `chunk_count`, `error_detail` | 422 for a malformed body, an empty list, more than `INGESTION_MAX_FILES` files or the same file twice; per-file `FAILED` with a reason (schema summary, path outside `INGESTION_DATA_DIR`, host not allowed) |
| `GET /ingestion/files` | - | Files under `INGESTION_DATA_DIR` (`.json`, `.csv`, `.txt`) | - |
| `GET /reference` | - | `record_counts` per loaded namespace, `events` | - |
| `GET /ui-config` | - | `reviewer_max_length`, `reviewer_pattern`, `reviewer_rule`, `reply_max_length`, `namespaces`, `approval_gate_enabled`, `approval_required_levels`, `max_review_clarifications` | - |
| `POST /workflows` | `{event_id, run_mode}` (`full` or `validate_only`) | Workflow view (`running`) | 404 unknown event; 422 invalid body |
| `GET /workflows` | - | Summaries: status, current step, cost, LLM calls | - |
| `GET /workflows/{id}` | - | Status, recorded results, trace, usage and cost, errors, recovered errors, pending review | 404 |
| `POST /workflows/{id}/resume` | none, or `HumanReply {review_id, reviewer, response}` | Workflow view | 404; 409 running (reply not applied), waiting for a reply, not waiting, or stale `review_id`; 422 invalid reviewer or reply |
| `GET /workflows/{id}/history` | - | Checkpoints in order | 404 |
| `GET /workflows/{id}/artifacts` | - | Recorded results, reviews, QA rejections | 404 |

Statuses: `running`, `awaiting_human_review`, `failed`, `interrupted`, `rejected`, `completed`,
`withheld` (finished but the briefing was withheld) and `incomplete` (stopped without an outcome, for
example after too many unclear review replies).

### 5.8 Ingestion and search

1. Each request is checked: local paths must resolve inside `INGESTION_DATA_DIR`; remote hosts must be in
   `INGESTION_ALLOWED_HOSTS` and resolve to a public address, and redirects are not followed; at most `INGESTION_MAX_FILES` per call.
2. Records are validated against the namespace's model; a schema mismatch returns `FAILED` with a
   field-by-field summary (up to six problems).
3. Valid records are upserted into `reference_records` (insert or update by kind and record ID).
4. Guidelines, products, CTD sections and events are indexed in FTS5 (`search_fts`) and embedded with
   `EMBEDDING_MODEL_NAME`.
5. Search combines `alpha * cosine + (1 - alpha) * BM25` (both normalised), `alpha = HYBRID_ALPHA`,
   restricted to the caller's candidate IDs.

### 5.9 Web console

| Part | Detail |
|---|---|
| `/` Dashboard | Every workflow with status, last step (readable labels), LLM calls and cost; KPI cards |
| `/data` Reference data | Record counts per loaded namespace; choose files and namespaces and ingest; per-file results; loaded events |
| `/workflows/new` | Event cards (authority, status, type) and run mode |
| `/workflows/:id` | Pipeline, live activity, review panel, resume button, result tabs |
| `src/components/Progress.tsx` | Seven stages in six steps: Validate event, then Resolve product and Retrieve evidence ("run in parallel"), Product review, Assess impact, Impact approval, Scribe briefing + QA. Stages not needed or not reached say so. The live activity lists newest first; a guard refusal reads "Call refused by the workflow guard and corrected (details in the Trace tab)". |
| `src/components/ReviewForm.tsx` | Header with the impact figures or candidate count, a follow-up note when the last reply left the question open, "What to judge", "Check before you decide", "Recorded assessment" or "Candidate products", and "Your decision"; reviewer remembered locally and validated against `reviewer_pattern` |
| `src/components/ResultViews.tsx` | Briefing with citation spans, validation, product, evidence, impact, reviews and QA, trace, checkpoints |
| `src/App.tsx` | Routes; list polling every 3 s while a run is active or the backend is down, else 10 s; backend-unreachable banner |
| `src/pages/WorkflowPage.tsx` | Polls 1 s running, 4 s awaiting review, 5 s failed or interrupted; stops on terminal statuses; not-found card; "Resume from the last checkpoint" |
| `src/services/api.ts` | Fetch wrapper; FastAPI 422 details formatted as `field: message`; a proxy 503 `backend_unreachable` marks the backend down |
| `vite.config.ts` | Dev server on port 3000; `/api` proxied to `BACKEND_URL` (default `http://localhost:8000`) |

## 6. Testing and QA

- [qa/GOAL.md](qa/GOAL.md): QA goal, ground rules and exit criteria.
- [qa/TEST_PLAN.md](qa/TEST_PLAN.md): test cases and results.
- [qa/ISSUES.md](qa/ISSUES.md): every issue found, ranked, with root cause, fix and retest result.
- `pytest tests/`: API tests (health, empty store, ingestion failures, path and host refusal, empty and duplicate requests, idempotent ingestion, unknown event and workflow, reviewer rule). They use temporary databases and start no workflow. They need the AWS keys in `.env`, and the idempotent-ingestion test calls Bedrock for embeddings. `uv sync` installs pytest; with the pip route, run `pip install pytest` first.
- `python evaluate.py`: regression cases from `samples/regression_cases.json` against the running API.
- `python demo_failure_recovery.py`: scripted failure and recovery, in process, against the real
  checkpoint database. It starts SYN-1002 with `assess_impact` failing `TOOL_RETRY_MAX_RETRIES + 1`
  times; the node fails with validation, product and evidence kept; a new runtime without the fault
  resumes from the last checkpoint and approves with the `review_id`; it prints each tool step and its
  retry count.

## 7. Deliverables checklist

| Brief, section 7 | Where |
|---|---|
| Runnable source code and concise README with setup and run instructions | This repository; [Quick start](#1-quick-start) |
| One architecture sketch and a short explanation of state, node responsibilities and design choices | [High-level design](#4-high-level-design), [Low-level design](#5-low-level-design) |
| End-to-end run for SYN-1002 with sample JSON outputs and evidence references | `samples/SYN-1002_failure_recovery_run.json` (full workflow view: validation, product, evidence IDs with verbatim excerpts, impact with CTD mappings, review, cited briefing); [Walkthrough](#2-walkthrough) |
| One test or scripted demonstration for failure and checkpoint recovery | `demo_failure_recovery.py`; walkthrough steps 11-12; [Failure and recovery](#43-failure-and-recovery) |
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
- Trace timestamps are the times of the surrounding checkpoints, not of the step itself: steps that ran in
  parallel share one start and end, and a review step's span includes the wait for the reviewer.
  `latency_ms` is the step's own measured time.
- `retry_count` counts failed runs of a step that reached a checkpoint; the retries the middleware makes
  inside one run are not counted.
- `resolve_product` and `retrieve_evidence` run concurrently inside one `ToolNode` step, not as separate
  graph branches, and only when the orchestrator requests both in one turn. If one of them fails, the step
  fails as a whole and both run again on resume.
- Product identity is a model judgement checked against the catalogue for consistency; the confidence is
  the model's own and is not calibrated.
- Evidence selection is capped at `RETRIEVAL_MAX_PASSAGES` guideline passages and has no minimum: the
  model may choose fewer when fewer are relevant.
- Embedding token usage is not included in the reported cost.
- A laptop going to sleep mid-run can trigger a node timeout; `NODE_TIMEOUT_RETRY_ATTEMPTS` retries it and
  resume recovers the rest. For long demos keep the machine awake (`caffeinate -i` on macOS).
- There is no authentication: the reviewer's identity is self-declared (validated against
  `reviewer_pattern`). A deployment would take it from an authenticated principal with a reviewer role.

What I would improve next:

- Persist the model's own retry attempts (inside the retry middleware) in the trace; today `retry_count`
  counts failed runs of a step.
- Stream progress over server-sent events instead of polling.
- Calibrate thresholds on more labelled events and extend the regression cases to every scenario.
- Track embedding usage and cost; add authentication and role-based reviewers.

## 9. Configuration reference

Settings come from the environment or `.env` (never committed); see `app/core/settings.py`. Startup fails
when the AWS keys are empty, when `CHAT_MODEL_NAME` or `REVIEW_MODEL_NAME` has no entry in `MODEL_PRICING`, or when
`FAULT_INJECTION_FAILURES > 0` without `FAULT_INJECTION_NODE`.

| Setting | Default | Used by |
|---|---|---|
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | required | Bedrock |
| `AWS_REGION_NAME`, `BOTO_CONNECT_TIMEOUT`, `BOTO_READ_TIMEOUT`, `BOTO_MAX_RETRY_ATTEMPTS` | `us-east-1`, 10, 120, 3 | Bedrock client |
| `CHAT_MODEL_NAME`, `REVIEW_MODEL_NAME` | `us.anthropic.claude-sonnet-5-5` | `CHAT_MODEL_NAME`: orchestrator, tools, QA review; `REVIEW_MODEL_NAME`: semantic validation, reviewer-reply classification |
| `EMBEDDING_MODEL_NAME`, `PROMPT_CACHE_ENABLED`, `PROMPT_CACHE_TTL` | `amazon.titan-embed-text-v2:0`, `true`, `5m` | Embeddings, prompt caching |
| `APPROVAL_GATE_ENABLED`, `APPROVAL_REQUIRED_LEVELS` | `true`, `[medium, high]` | `assess_impact` approval rule; console text |
| `KNOWN_EVENT_STATUSES`, `NON_FINAL_STATUSES` | `[final, draft]`, `[draft]` | Validation status flag, retrieval eligibility, non-final banner and type |
| `MAX_REVIEW_CLARIFICATIONS` | 3 | Guard `finished` rule |
| `NODE_TIMEOUT_SECONDS`, `NODE_TIMEOUT_RETRY_ATTEMPTS` | 600, 2 | Node timeout and its retry |
| `EXTRACTION_CONFIDENCE_THRESHOLD`, `PRODUCT_MATCH_MIN_CONFIDENCE` | 0.85, 0.75 | Validation warning, ambiguity |
| `MAX_QA_REGENERATIONS`, `LLM_CORRECTION_ATTEMPTS` | 2, 2 | Briefing rewrites, structured-output re-asks |
| `HYBRID_ALPHA`, `RETRIEVAL_CANDIDATES`, `RETRIEVAL_MAX_PASSAGES` | 0.5, 6, 3 | Search and evidence selection |
| `GRAPH_RECURSION_LIMIT`, `TOOL_MAX_REPEATED_CALLS` | 60, 2 | Run bound, guard repeat rule |
| `MODEL_RETRY_MAX_RETRIES`, `TOOL_RETRY_MAX_RETRIES`, `RETRY_INITIAL_DELAY_SECONDS` | 2, 2, 0.5 | Middleware retries |
| `INGESTION_DATA_DIR`, `INGESTION_ALLOWED_HOSTS`, `INGESTION_MAX_FILES` | `data/`, empty, 200 | Ingestion |
| `FAULT_INJECTION_NODE`, `FAULT_INJECTION_FAILURES` | unset, 0 | Failure demonstration |
| `REFERENCE_DB_PATH`, `CHECKPOINT_DB_PATH` | `var/reference.sqlite`, `var/checkpoints.sqlite` | SQLite stores |
| `INTERNAL_AUTHORITY` | `Internal` | Guidelines from this authority are eligible evidence for every event, alongside those from the event's own authority |
| `LLM_REPLAY_MODE`, `LLM_REPLAY_DIR` | `off`, `samples/llm_replay` | `off` calls Bedrock. `record` also saves every model request and response under `LLM_REPLAY_DIR`; `replay` answers only recorded requests, without AWS. No recordings are shipped. |

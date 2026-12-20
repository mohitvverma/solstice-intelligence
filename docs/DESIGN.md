# Design reference

Detail behind the [README](../README.md): low-level design, status model, data stores, security notes,
configuration and the optional web console.

## Low-level design

### 5.1 Module map

| File | Holds |
|---|---|
| `main.py` | FastAPI app, lifespan (reference store and workflow runtime), read endpoints: `/health`, `/reference`, `/ui-config`, `/workflows`, `/workflows/{id}`, `/history`, `/artifacts` |
| `app/routes.py` | `POST /workflows` (start) and `POST /workflows/{id}/resume` |
| `app/service.py` | `run_workflow` (per-workflow lock, background run), `get_workflow` (status, trace, usage, pending review derived from checkpoints), `open_workflow_runtime` |
| `app/graphs.py` | `guard` and `create_graph`: model node, guard node, `ToolNode`, middleware, timeout and retry policies |
| `app/tools.py` | The six tools and `ALL_TOOLS` |
| `app/helper.py` | `generate_checked`: structured output, a code check, and a re-ask with the problems; `tool_error_content`: the error envelope of a refused tool call |
| `app/models.py` | `WorkflowDependencies`, `WorkflowRuntime`, request bodies (`StartWorkflowRequest`, `HumanReply`) and structured-output schemas |
| `app/state_schema.py` | `WorkflowState` and the typed shape of every recorded result (`ValidationResult`, `ProductResolution`, `GuidelineRetrieval`, `ImpactAssessment`, `ReviewDecision`, `ScribeDraft`) |
| `app/utils.py` | `FaultInjector` |
| `app/prompts/agent_prompts.py` | Every prompt and the fixed review questions |
| `app/core/settings.py` | `config_settings` (pydantic-settings) and its startup validation |
| `app/core/llm.py` | Bedrock chat and embedding models; system message with a cache point; `RecordedBedrockClient`, which records Bedrock responses to `LLM_REPLAY_DIR` or replays them |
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
| `resolve_product` | `event_id`, `reviewer_product_id` | `ProductResolutionAnswer` (`ProductJudgement` with matched, conflicting and unstated attributes; `RegistrationScopeJudgement`) | Judged IDs must be candidates; a product whose catalogue strength or dosage form differs from the event's cannot be judged consistent, and every candidate equal to the event on brand, ingredient, strength and dosage form must be; a match below `PRODUCT_MATCH_MIN_CONFIDENCE` without a reviewer becomes `ambiguous` | `product_resolution` with status, selected product, candidates and dispositions, registrations and scope |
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
  messages), timestamps, `retry_count`, references (evidence, product and registration IDs, or requested
  tools), latency, token usage and cost. A tool row's `ended_at` is recorded by the tool and `started_at`
  is that minus its measured run time; `retry_count` adds the retries inside the run (`metadata.retries`)
  to the attempts of earlier failed runs (read from the stored node error). A model turn's requested
  tools include calls the guard refused, read from the `blocked_by: guard` tool messages that follow it.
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


### 4.6 Data stores

| Store | Contents | Access |
|---|---|---|
| `reference_records` (SQLite) | Validated JSON per record, keyed by kind and record ID | Fixed parameterised queries; no text-to-SQL |
| `search_fts` (SQLite FTS5) and embeddings | Guidelines, products, CTD sections, events | Hybrid: BM25 and Titan cosine, combined with `HYBRID_ALPHA`, limited to the caller's candidate IDs |
| Checkpoints (SQLite) | Graph state after every step, pending interrupts, task errors | LangGraph `AsyncSqliteSaver` |

Registrations and source documents are looked up by exact key, never by similarity.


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

## Configuration reference

Settings come from the environment or `.env` (never committed); see `app/core/settings.py`. Startup fails
when the AWS keys are empty (unless `LLM_REPLAY_MODE=replay`), when `CHAT_MODEL_NAME` or `REVIEW_MODEL_NAME` has no entry in `MODEL_PRICING`, or when
`FAULT_INJECTION_FAILURES > 0` without `FAULT_INJECTION_NODE`.

| Setting | Default | Used by |
|---|---|---|
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | required unless `LLM_REPLAY_MODE=replay` | Bedrock |
| `LLM_REPLAY_MODE`, `LLM_REPLAY_DIR` | `off`, `samples/llm_replay/` | `off`: live Bedrock; `record`: live, and each response is saved; `replay`: saved responses only, no AWS |
| `AWS_REGION_NAME`, `BOTO_CONNECT_TIMEOUT`, `BOTO_READ_TIMEOUT`, `BOTO_MAX_RETRY_ATTEMPTS` | `us-east-1`, 10, 120, 3 | Bedrock client |
| `CHAT_MODEL_NAME`, `REVIEW_MODEL_NAME` | `us.anthropic.claude-sonnet-5-5` | `CHAT_MODEL_NAME`: orchestrator, tools, QA review; `REVIEW_MODEL_NAME`: semantic validation, reviewer-reply classification |
| `EMBEDDING_MODEL_NAME`, `PROMPT_CACHE_ENABLED`, `PROMPT_CACHE_TTL` | `amazon.titan-embed-text-v2:0`, `true`, `5m` | Embeddings, prompt caching |
| `APPROVAL_GATE_ENABLED`, `APPROVAL_REQUIRED_LEVELS` | `true`, `[medium, high]` | `assess_impact` approval rule; console text |
| `KNOWN_EVENT_STATUSES`, `NON_FINAL_STATUSES` | `[final, draft]`, `[draft]` | Validation status flag, retrieval eligibility, non-final banner and type |
| `MAX_REVIEW_CLARIFICATIONS` | 3 | Guard `finished` rule |
| `NODE_TIMEOUT_SECONDS`, `NODE_TIMEOUT_RETRY_ATTEMPTS` | 600, 2 | Node timeout and its retry |
| `EXTRACTION_CONFIDENCE_THRESHOLD`, `PRODUCT_MATCH_MIN_CONFIDENCE` | 0.85, 0.75 | Validation warning, ambiguity |
| `MAX_QA_REGENERATIONS`, `LLM_CORRECTION_ATTEMPTS` | 2, 2 | Briefing rewrites, structured-output re-asks |
| `HYBRID_ALPHA`, `RETRIEVAL_CANDIDATES`, `RETRIEVAL_MAX_PASSAGES`, `RETRIEVAL_MIN_PASSAGES` | 0.5, 6, 3, 2 | Search and evidence selection; fewer guideline passages than the minimum is recorded as `below_minimum` |
| `SEMANTIC_VALIDATION_ENABLED` | `true` | `false` skips the model's semantic review, so `validate_event` makes no model call |
| `GRAPH_RECURSION_LIMIT`, `TOOL_MAX_REPEATED_CALLS` | 60, 2 | Run bound, guard repeat rule |
| `MODEL_RETRY_MAX_RETRIES`, `TOOL_RETRY_MAX_RETRIES`, `RETRY_INITIAL_DELAY_SECONDS` | 2, 2, 0.5 | Middleware retries |
| `INGESTION_DATA_DIR`, `INGESTION_ALLOWED_HOSTS`, `INGESTION_MAX_FILES` | `data/`, empty, 200 | Ingestion |
| `FAULT_INJECTION_NODE`, `FAULT_INJECTION_FAILURES` | unset, 0 | Failure demonstration |
| `REFERENCE_DB_PATH`, `CHECKPOINT_DB_PATH` | `var/reference.sqlite`, `var/checkpoints.sqlite` | SQLite stores |
| `INTERNAL_AUTHORITY` | `Internal` | Guidelines from this authority are eligible evidence for every event, alongside those from the event's own authority |
| `LLM_REPLAY_MODE`, `LLM_REPLAY_DIR` | `off`, `samples/llm_replay` | `off` calls Bedrock. `record` also saves every model request and response under `LLM_REPLAY_DIR`; `replay` answers only recorded requests, without AWS. No recordings are shipped. |

## Web console

Web console (`webapp-react/`, Vite + React + TypeScript + Tailwind + zustand):

```bash
cd webapp-react && npm install
BACKEND_URL=http://localhost:8000 npm run dev    # http://localhost:3000; /api is proxied to the backend
npm run build                                    # type-check and production build
```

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

## Screenshots and video

| Reference data | New workflow |
|---|---|
| ![Reference data](images/reference-data.jpg) | ![New workflow](images/new-workflow.jpg) |
| **Parallel steps running** | **Product review (SYN-1010)** |
| ![Parallel steps](images/run-parallel.jpg) | ![Product review](images/product-review.jpeg) |
| **Completed, cited briefing (SYN-1002)** | |
| ![Completed briefing](images/completed-briefing.jpeg) | |

The walkthrough video (`solstice-walkthrough.mov`) is supplied separately with the submission. It opens with slides ([docs/video/slides.html](video/slides.html)) that introduce ingestion and each scenario, then runs every scenario live and opens each result tab.

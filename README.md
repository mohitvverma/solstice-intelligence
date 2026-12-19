# Solstice Intelligence - RIA + Scribe workflow harness

A checkpointed LangGraph agent that takes a synthetic regulatory event through validation, product
resolution, evidence retrieval, impact assessment, human review and a quality-reviewed Scribe briefing.
An orchestrator model decides what to do next from the results of six tools; each tool combines a
model's judgement, returned as structured output, with deterministic checks in code. All data is synthetic.

## Setup

```bash
uv sync                       # or: python -m venv .venv && pip install -r requirements.txt
cp .env.example .env          # then fill in the AWS keys (see Configuration)
uvicorn main:app --reload     # Swagger at http://127.0.0.1:8000/docs
python seed_reference_data.py # asks the ingestion API to load every file under data/ (server must be running)
python evaluate.py            # runs the regression cases against the running API
```

## Using the API

| Call | Purpose |
|---|---|
| `POST /ingestion/ingest` | The only data-loading endpoint. Takes one request or a list; each names a file: `pre_signed_url` (a local path or an http(s) URL), `file_type` (`json`, `csv`, `txt`) and `namespace_name` (`events`, `products`, `registrations`, `guidelines`, `taxonomy`, `source_documents`). The server validates and stores the records and indexes guidelines, products, CTD sections and events for hybrid search. It returns one result per file with `status` (`COMPLETED` or `FAILED`), `chunk_count` and `error_detail`. A malformed request returns `422` before anything is loaded. |
| `POST /workflows` `{"event_id": "SYN-1002"}` | Starts a workflow and runs it until it finishes, pauses for a human review or fails; returns the workflow view. `run_mode: "validate_only"` stops after validation. |
| `GET /workflows/{id}` | Status, recorded results, trace, token usage and cost, errors, and any pending human review. |
| `POST /workflows/{id}/resume` | With no body: continues a failed or interrupted workflow from its last checkpoint. With `{"reviewer": "...", "response": "..."}`: answers a pending human review in free text. |
| `GET /workflows` | Every workflow in the checkpoint store with status, last step, cost and LLM calls. |
| `GET /workflows/{id}/history` | The SQLite checkpoints of one workflow in order, with the steps completed, any pending review and any failed step at each one. |
| `GET /workflows/{id}/artifacts` | Each recorded result, plus the human reviews. |

Nothing is loaded at startup: data enters only through the ingestion endpoint. Starting a workflow before ingestion returns `409` naming what is missing. The endpoint only reads local files inside `INGESTION_DATA_DIR` (default `data/`), and only fetches URLs whose host is listed in `INGESTION_ALLOWED_HOSTS` (empty by default).

## Design

The agent is built the way the cox-chatbot agent is built: a `StateGraph` with a model node, a guard node and a LangGraph `ToolNode`, with tools defined as plain functions, registered with `tool(fn, parse_docstring=True)` and imported as `ALL_TOOLS`. It does not use `create_agent`.

```mermaid
flowchart LR
  S([start]) --> M[model]
  M -->|tools_condition: tool calls| G[guard]
  M -->|tools_condition: no tool call| E([end])
  G -->|Command goto tools| T[tools: ToolNode]
  G -->|Command goto model: every call refused| M
  T --> M
```

- **model**: the orchestrator. It calls the chat model with `ORCHESTRATOR_PROMPT` and every tool bound, through LangChain's `ModelRetryMiddleware`, which retries transient errors with backoff. The prompt gives the goal, what each tool does, how to read a result and when to stop; there is no fixed step script. The run ends when the model answers without calling a tool.
- **tools_condition**: LangGraph's prebuilt router, which sends tool calls to the guard and ends the run otherwise.
- **guard**: the deterministic workflow contract, in the slot of cox's `retry_guard`. It reads the recorded state and refuses a call, answering it with an error `ToolMessage`, when:
  - the workflow is finished;
  - the tool name is unknown;
  - the same call has been repeated too often (`TOOL_MAX_REPEATED_CALLS`);
  - the call's `event_id` is not the event under assessment;
  - a prerequisite is missing;
  - a human gate is open (an ambiguous product, or an impact assessment awaiting approval);
  - the arguments do not match the recorded results.

  It routes with `Command(goto=...)`.
- **tools**: `ToolNode(ALL_TOOLS)` with `awrap_tool_call` composing LangChain's `ToolErrorMiddleware` around `ToolRetryMiddleware`, the composition the LangChain docs prescribe. `ToolRetryMiddleware` retries transient errors (connection errors and timeouts). `ToolErrorMiddleware` returns a `ToolException` (a refusal the model can fix) to the model as an error `ToolMessage`. Every other exception propagates and fails the node, so the checkpoint keeps the error and the run can be resumed.
- Every node has a LangGraph `TimeoutPolicy` (`NODE_TIMEOUT_SECONDS`), and every run a `recursion_limit` (`GRAPH_RECURSION_LIMIT`).

### Tools (`app/tools.py`)

Every tool takes its inputs as its own arguments and reads only reference data, through `ToolRuntime.context`; no tool reads graph state. A tool that records a result returns `Command(update=...)` with its `ToolMessage`, as the LangChain docs describe for tools that update state. Every result has one shape: `{success, message, data, metadata}`, where `metadata` carries the tool, the thread, the execution time, the token usage and `workflow_finished`.

| Tool | Inputs | What it does |
|---|---|---|
| `validate_event` | `event_id` | Runs deterministic checks: schema, identity, provenance, status, dates, extraction confidence, source document. Then a model reviews an event that passed them for semantic problems: a summary or fields that contradict the text, embedded instructions, implausible content. Model findings can only add warnings, which send the assessment to review; they never pass or fail an event. |
| `resolve_product` | `event_id`, `reviewer_product_id` | Searches the catalogue (hybrid) with what the event states and gets the candidates' registrations. A model judges every candidate and every registration's scope. Code checks the answer against the catalogue and re-asks with the problems. A low-confidence match becomes ambiguous; product identity is never guessed. After a reviewer's choice, the tool is called again with that product. |
| `retrieve_evidence` | `event_id`, `queries` | Filters the eligible guidelines in code: authority, status, effective date, supersession. Searches them (hybrid) with the orchestrator's queries and adds the source document. A model chooses the evidence, and code checks the IDs and the passage limit. Excerpts are stored verbatim, and the event record (`EVT:`) is always added. |
| `assess_impact` | `event_id`, validation status, product status, product, registrations in scope, evidence IDs | A model assesses level, type, domains and CTD mapping from the evidence, the full taxonomy and related events (hybrid). Code checks taxonomy codes, recorded evidence, draft-never-confirmed, no-match-means-undetermined, and no medium or high impact without a registration in scope. Material impact, or a validation review, requires approval; an undetermined impact withholds the briefing. |
| `request_human_review` | `kind`, `event_id`, `summary`, candidates, `clarification` | Calls LangGraph `interrupt` inside the tool. A model classifies the reviewer's free-text reply as confirm, deny or unclear, and a product choice must be one of the candidates. |
| `write_briefing` | `event_id`, evidence IDs, impact level, type, CTD sections, unresolved items | A model drafts the briefing. Code checks that every claim cites recorded evidence and quotes it verbatim, and re-asks otherwise. A reviewer model then judges each claim. A failing draft is rewritten with the issues, up to `MAX_QA_REGENERATIONS` times; then the briefing is recorded with citation spans, or withheld. |

`resolve_product` and `retrieve_evidence` do not depend on each other; the orchestrator calls them in the same turn and `ToolNode` runs them concurrently.

### Deterministic versus LLM

| Deterministic (code) | LLM (structured output, checked in code) |
|---|---|
| Every validation check the brief names | Semantic review of the event (warnings only) |
| Guideline eligibility; hybrid ranking | Which product, and each registration's scope |
| Every answer checked against the catalogue and corpus, re-asked with the problems | Which passages are evidence |
| Verbatim quotes and citation spans | Impact level, type, CTD mapping, rationale |
| The workflow contract (guard), human gates, retries, timeouts, checkpoints | The orchestrator's next step and queries; the briefing; the QA meaning review; the reviewer's intent |

### Code layout

| File | Holds |
|---|---|
| `app/graphs.py` | `guard` and `create_graph` (middleware, the model node, `ToolNode`, edges) |
| `app/tools.py` | The six tools and `ALL_TOOLS` |
| `app/prompts/agent_prompts.py` | Every prompt: orchestrator, event review, product resolution, evidence selection, impact assessment, briefing, briefing review, reviewer reply, and the short instructions |
| `app/helper.py` | `generate_checked`: structured output, a code check, and a re-ask with the problems |
| `app/models.py` | Runtime dependencies, request bodies, and the structured-output schemas |
| `app/service.py` | `run_workflow`, `get_workflow` (status, trace and usage derived from the checkpoint), `open_workflow_runtime` |
| `app/routes.py`, `main.py` | Start and resume; app wiring and the read endpoints |
| `app/state_schema.py`, `app/utils.py` | `WorkflowState`; the fault injector |
| `app/core/` | `config_settings`, model functions, usage totals, reference store, ingestion, hybrid search |

- **State.** `messages` (the orchestrator conversation), the identity fields and one key per recorded result: `validation`, `product_resolution`, `guideline_retrieval`, `impact_assessment`, `reviews`, `qa_rejections` (every draft the QA review rejected, with its issues) and `scribe_draft`.
- **Checkpoints.** `AsyncSqliteSaver.from_conn_string(...)`, set up at startup as cox does. It is the only workflow record. Status is derived from it: running, failed, awaiting_human_review, interrupted, rejected, completed, or incomplete (the orchestrator stopped before an outcome).
- **Trace, tokens and latency.** Derived from the checkpointed messages. Each model turn contributes its tool calls, token usage, cost and Bedrock latency. Each tool result contributes its status, message, execution time and the usage of the model calls inside the tool.
- **Prompt caching.** Every system prompt sits before a cache point.
- **Hybrid search** (`app/core/vector_db/`). SQLite FTS5 BM25 and Titan embeddings are normalized and combined with `HYBRID_ALPHA`. Each search is limited to its own candidate IDs.

## Failure and recovery demonstration

```bash
FAULT_INJECTION_NODE=assess_impact FAULT_INJECTION_FAILURES=3 uvicorn main:app
# POST /workflows {"event_id": "SYN-1002"} -> the tool fails three times (one try and two retries), the node fails,
#   and the status is "failed"; validation, product resolution and evidence stay recorded in the checkpoint
# restart without the variables, then POST /workflows/{id}/resume -> only the failed step runs again
```

`FAULT_INJECTION_NODE` takes a tool name. The injected `ConnectionError` is retried by `ToolRetryMiddleware`. When the retries run out it propagates, and the failed step is the only one that runs again on resume.

## Human review (LangGraph `interrupt`)

`request_human_review` calls `interrupt(request)`. The request is stored in the SQLite checkpoint, so it survives a restart, and the workflow resumes with `Command(resume=...)` on the same thread; only that tool call runs again.

| Review | Open when | A reply that settles it |
|---|---|---|
| `product_resolution` | the product resolution is ambiguous (SYN-1010 states no strength) | names exactly one candidate ("the 20 mg tablet", "PRD-002"), or rejects the event |
| `impact_approval` | the assessment needs approval (medium or high impact, or a validation review; GL-012, GL-013) | approves or rejects the assessment |

```bash
curl -X POST localhost:8000/workflows -d '{"event_id": "SYN-1002"}' -H 'content-type: application/json'
curl localhost:8000/workflows/<id>            # status "awaiting_human_review", pending_review.kind == "impact_approval"
curl -X POST localhost:8000/workflows/<id>/resume -H 'content-type: application/json' \
  -d '{"reviewer": "reg.lead", "response": "Yes, approved. Go ahead with the briefing."}'
```

What each decision leads to:
- **Unclear:** the orchestrator asks again with a clarification.
- **Deny:** the workflow is finished as `rejected`.
- **Confirm a product:** `resolve_product` records the reviewer's choice.
- **Approve the assessment:** the briefing is written.

`APPROVAL_GATE_ENABLED=false` skips the approval review.

## Bonus items from the brief

| Item | Where |
|---|---|
| True parallel branches | `resolve_product` and `retrieve_evidence` run in the same `ToolNode` step |
| Human-review pause and resume | `request_human_review` (`interrupt`) |
| Citation-span verification | `write_briefing`: verbatim quotes checked in code, spans stored on every claim |
| A second event type | SYN-1003, an FDA safety communication |
| Token and latency tracking | `usage` and `trace` in the workflow view |
| Regression evaluation script | `evaluate.py` with `samples/regression_cases.json` |

## Configuration

Settings are read from the environment or `.env`, which is never committed:
- **AWS:** `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` (both required), `AWS_REGION_NAME`, `BOTO_CONNECT_TIMEOUT`, `BOTO_READ_TIMEOUT`, `BOTO_MAX_RETRY_ATTEMPTS`.
- **Models:** `CHAT_MODEL_NAME` and `REVIEW_MODEL_NAME` (default `us.anthropic.claude-sonnet-5-5`), `EMBEDDING_MODEL_NAME`, `PROMPT_CACHE_ENABLED`, `PROMPT_CACHE_TTL`.
- **Retrieval:** `HYBRID_ALPHA`, `RETRIEVAL_CANDIDATES`, `RETRIEVAL_MAX_PASSAGES`.
- **Thresholds and gates:** `EXTRACTION_CONFIDENCE_THRESHOLD`, `PRODUCT_MATCH_MIN_CONFIDENCE`, `APPROVAL_GATE_ENABLED`.
- **Limits:** `MAX_QA_REGENERATIONS`, `LLM_CORRECTION_ATTEMPTS`, `GRAPH_RECURSION_LIMIT`, `TOOL_MAX_REPEATED_CALLS`.
- **Retries and timeouts:** `MODEL_RETRY_MAX_RETRIES`, `TOOL_RETRY_MAX_RETRIES`, `RETRY_INITIAL_DELAY_SECONDS`, `NODE_TIMEOUT_SECONDS`.
- **Ingestion:** `INGESTION_DATA_DIR`, `INGESTION_ALLOWED_HOSTS`, `INGESTION_MAX_FILES`.
- **Fault injection:** `FAULT_INJECTION_NODE`, `FAULT_INJECTION_FAILURES`.
- **Storage:** `REFERENCE_DB_PATH`, `CHECKPOINT_DB_PATH`.

## Assumptions and limitations

- The confidence threshold (0.85) and the product-match minimum (0.75) are assumptions; the brief gives none.
- The orchestrator chooses the order of steps, and the guard refuses any order the workflow does not allow. A poor choice costs a turn, bounded by `GRAPH_RECURSION_LIMIT`. If the orchestrator stops before an outcome, the workflow reports `incomplete`.
- QA combines code checks, which prove that every quote exists verbatim in a recorded passage, with a model review of meaning, which can still miss a subtle overstatement.
- A registration is in scope only when it is active and regulated by the event's issuing authority. A guideline superseded by another eligible guideline is excluded from retrieval.
- A reference database created before the search index held products, CTD sections and events needs re-ingesting.

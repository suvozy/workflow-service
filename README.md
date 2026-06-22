# Workflow Execution Service

A minimal REST API for defining and executing ordered step workflows.

---

## Running Locally

**Prerequisites:** Python 3.11+

```bash
# Install dependencies
pip install -r requirements.txt

# Start the server
uvicorn main:app --reload

# Interactive API docs (Swagger UI)
open http://localhost:8000/docs

# Run tests
pytest tests/ -v
```

---

## API Reference

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/workflows` | Create a workflow definition |
| `GET`  | `/workflows/{workflowId}` | Retrieve a definition |
| `POST` | `/workflows/{workflowId}/executions` | Trigger an execution (202 Accepted) |
| `GET`  | `/executions/{executionId}` | Poll execution state + per-step detail |
| `GET`  | `/workflows/{workflowId}/executions` | List all executions for a workflow |

### Example: end-to-end contract review

```bash
# 1. Create the workflow
curl -s -X POST http://localhost:8000/workflows \
  -H "Content-Type: application/json" \
  -d '{
    "workflowId": "contract-review",
    "steps": [
      {"name": "validate", "input": {"contractId": "123"}},
      {"name": "approve"},
      {"name": "execute"}
    ]
  }' | jq

# 2. Trigger an execution
curl -s -X POST http://localhost:8000/workflows/contract-review/executions \
  -H "Content-Type: application/json" \
  -d '{}' | jq
# → { "executionId": "abc123", "status": "pending", ... }

# 3. Poll for status
curl -s http://localhost:8000/executions/abc123 | jq

# 4. Pass runtime input (e.g. contractId not known at definition time)
curl -s -X POST http://localhost:8000/workflows/contract-review/executions \
  -H "Content-Type: application/json" \
  -d '{"input": {"contractId": "456"}}' | jq

# 5. List all executions
curl -s http://localhost:8000/workflows/contract-review/executions | jq
```

---

## Architecture

```
┌────────────────────────────────────────────────┐
│                  FastAPI Routes                 │
│  POST /workflows   GET /executions/:id   etc.  │
└───────────────────┬────────────────────────────┘
                    │
        ┌───────────▼───────────┐
        │   WorkflowExecutor    │  creates execution, drives steps
        └───────────┬───────────┘
                    │ dispatches by step name
        ┌───────────▼───────────┐
        │    Handler Registry   │  validate / approve / execute / noop
        └───────────────────────┘
                    │ reads/writes
        ┌───────────▼───────────┐
        │    InMemoryStore      │  workflows + executions (thread-safe)
        └───────────────────────┘
```

### Execution flow

```
POST /workflows/:id/executions
  │
  ├─ create_execution()  →  save to store as "pending"  →  return 202 immediately
  │
  └─ background_task: executor.run()
       │
       ├─ mark execution "running"
       │
       ├─ for each step:
       │    ├─ mark step "running"  →  persist
       │    ├─ dispatch to handler(step_input, context)
       │    ├─ merge output into context
       │    └─ mark step "completed"  →  persist
       │
       └─ mark execution "completed"  →  persist
```

### Step context

A shared `context` dict threads through all steps:

- **Seeded** from the caller's `ExecuteRequest.input`
- **After each step**, output is merged in two ways:
  - **Namespaced**: `context["validate"]["valid"]` — always unambiguous
  - **Flat**: `context["valid"]` — convenient shorthand for single-key outputs

This lets a downstream step like `approve` inspect the `validate` result without
any explicit wiring in the workflow definition.

### File layout

```
workflow-service/
├── main.py        # FastAPI app + all routes
├── models.py      # Pydantic data models
├── store.py       # Thread-safe in-memory storage
├── executor.py    # Sequential step runner + context management
├── handlers.py    # Step handler registry (validate / approve / execute / noop)
├── tests/
│   └── test_workflow.py
├── requirements.txt
└── README.md
```

---

## Key Assumptions

1. **Step handlers are internal.** Steps are identified by name and dispatched
   to registered Python functions. There is no external plugin system or
   user-supplied code execution. Unknown step names fall back to a `noop` handler
   that echoes the step's static input and returns `{"status": "ok"}`.

2. **Sequential step execution.** Steps run one at a time, in definition order.
   There is no parallel branching. A failed step halts the execution immediately;
   remaining steps are left in `"pending"`.

3. **Each POST creates a new independent execution.** Idempotency is not enforced;
   two identical POSTs yield two separate executions with distinct IDs.

4. **Flat context merging can collide.** If two steps produce the same output key,
   the later step's value wins in the flat namespace. The namespaced form
   (`context["step_name"]`) is always safe.

5. **Workflow definitions are immutable after creation.** There is no `PUT`/`PATCH`
   endpoint. Changing a workflow requires creating a new `workflowId`.

6. **No authentication.** The API is open, suitable for local/internal use.

---

## Tradeoffs

| Decision | Why | Cost |
|---|---|---|
| In-memory store | Zero dependencies, trivially simple | Lost on restart; no horizontal scaling |
| FastAPI `BackgroundTasks` | Avoids a broker (Redis/SQS); 202 pattern works naturally | Tasks run in-process and are lost on crash |
| Synchronous step execution | Easy to reason about; deterministic | Slow steps block the background task thread |
| Name-based handler dispatch | Simple, readable | Adding step types requires code changes |
| Flat + namespaced context | Convenient for simple pipelines | Flat namespace has collision risk |
| Module-level store singleton | Pragmatic for a single process | Harder to test without unique IDs per test |

---

## What I Would Improve with an Additional Week

### Durability
Replace the in-memory store with Postgres (SQLAlchemy + Alembic migrations).
The `WorkflowExecution` and `StepExecution` models map naturally to relational
tables, with `executionId` as primary key and a foreign key to `workflows`.

### Reliable async execution
Move execution out of `BackgroundTasks` (in-process, lost on crash) into a
proper task queue — Celery + Redis, or a cloud equivalent (SQS + Lambda).
This enables retries, dead-letter queues, and horizontal scaling.

### External / user-defined step types
Extend the step DSL to support:
```json
{
  "name": "notify",
  "type": "http",
  "url": "https://hooks.example.com/notify",
  "method": "POST"
}
```
The executor would POST the step's input + context to the URL and treat the
response body as the step's output. This decouples step logic from the service
entirely.

### Conditional branching
Add a `"when"` predicate to steps so a step is skipped (not failed) when its
condition evaluates to false against the current context:
```json
{"name": "approve", "when": "{{validate.valid}} == true"}
```

### Retry & timeout policies
Per-step configuration:
```json
{"name": "validate", "retries": 3, "timeoutSeconds": 30, "backoffSeconds": 2}
```

### Idempotent execution triggers
Accept an `Idempotency-Key` header on `POST /executions` to prevent duplicate
executions from network retries.

### Observability
- Structured logging (structlog) with `executionId` and `stepName` on every log line
- Prometheus metrics: execution duration, step failure rate, queue depth
- OpenTelemetry traces spanning the full execution lifecycle

### Authentication & multi-tenancy
OAuth2 / API key auth with per-workflow access controls, so different teams can
own and isolate their workflow definitions.

# Reliable LLM tool execution

A runnable Python/FastAPI reference by [Felipe Nóbrega](https://www.felipenobrega.com.br/en).
A model's tool call is a proposal. The backend must decide whether it is permitted,
current, confirmed and safe to execute again.

**Synthetic fixtures. Scripted planner. No live LLM, payment or messaging calls.**
This is an independent teaching implementation, not the source of a client product.

## Run locally

Python 3.12 is the tested version. No account, API key, Docker or paid service is needed.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8771
```

Open http://127.0.0.1:8771 and choose a scenario. API documentation is at `/docs`.
Keep the server on localhost: the public fixture tokens are not real authentication.
Only `DEMO_DB_PATH` configures the local SQLite path; production environment files
and databases are never loaded. The default database is `.demo-data/state.sqlite`.
Each UI scenario uses its own temporary database and leaves this database unchanged.

## Six inspectable workflows

| Scenario | Observable outcome |
| --- | --- |
| Confirmed order | Catalog price, current confirmation and exactly one order |
| Repeated request | Durable replay; no second order or simulated gateway attempt |
| Tenant boundary | Foreign cart refused before side effects |
| Uncertain result | Human-review state; automatic retry blocked, including a new key |
| Changed cart | Old confirmation refused after a cart version change |
| Read-only identity | Write refused even if a response could otherwise be replayed |

The UI shows decisions, HTTP responses and persisted counters from actual backend
execution. `app/scenarios.py` defines the fixtures and deterministic assertions.
`tests/test_workflow.py` also checks concurrent checkout attempts and reopening the
same SQLite database after an application restart.

## Boundary design

```text
Untrusted typed proposal
  -> fixture identity and write permission
  -> tenant/cart scope
  -> idempotency key + canonical payload hash
  -> server-owned price, stock and cart version
  -> trusted confirmation ticket (five-minute validity)
  -> SQLite transaction
  -> completed order OR explicit uncertainty + human review
```

The key is scoped by tenant and actor. Reusing it with a different payload returns
409. SQLite `BEGIN IMMEDIATE` and a unique `(tenant, cart)` order constraint prevent
concurrent duplicate orders in this one-process local reference. A confirmation is
issued through a separate endpoint and invalidated by subsequent cart changes.

Real customer authentication, trusted channel input, distributed workers, provider
idempotency, reconciliation, timeouts and recovery after a real network failure are
**not implemented**. The gateway is an atomic local simulator; it does not prove
exactly-once delivery across a database and an external service. A production model
must never receive authority to mint its own customer confirmations.

## Verify and reproduce the measurements

```sh
.venv/bin/python -m pytest -q
.venv/bin/python scripts/benchmark.py --repetitions 20
```

The committed [JSON](evidence/benchmark.json) and [CSV](evidence/benchmark.csv)
record 120 measured workflow runs: six fixed scenarios repeated 20 times, after one
warm-up per scenario. The runner asserts every deterministic condition and records
source/dataset hashes and runtime versions. Failed checks stop the run.

Timing covers an in-process ASGI scenario request, disposable fixture creation and
several engine actions. It is **not** model accuracy, production latency, throughput
or availability. Zero model/provider cost means zero invocations; computer and
infrastructure costs are not measured. Re-running replaces the measurement files.

## Project map

- `app/models.py`: strict proposal union; unexpected fields and coerced quantities refused.
- `app/engine.py`: SQLite state, scope, confirmation, idempotency and business rules.
- `app/main.py`: API boundary and local UI.
- `app/scenarios.py`: isolated fixtures and observable checks.
- `app/static/`: English browser demo, without external fonts or trackers.
- `scripts/benchmark.py`: reproducible local measurements.
- `docs/engineering-case.md`: production motivation, reference choices and limits.
- `docs/personal-video-script.md`: optional first-person introduction for Felipe to record.

## Demo video and personal introduction

A 66-second browser walkthrough with explicitly labelled synthetic English narration
is available in [the GitHub release](https://github.com/felipenobrg/llm-workflow-reliability-demo/releases/tag/v0.1.0). The narration transcript is
[here](docs/demo-narration.txt). It demonstrates the reference, not my spoken English;
an employer's personal video requires my own recording.

## Why I built this

My applied-AI work connects language models to real operational systems. A useful
answer and a confirmed business effect require different evidence. This reference
makes those backend decisions inspectable without exposing private source code,
customer data or operational credentials. It demonstrates backend engineering
around agent actions; it is not a demonstration of a live model's reasoning.

MIT license. See [LICENSE](LICENSE).

# From a tool proposal to a verified business effect

## Production motivation

I build SaaS, integrations and LLM applications for operational workflows. One private
sales CRM integrates retrieval with pgvector and 19 registered AI tools. The public
engineering problem is how to keep model suggestions separate from authoritative
prices, permissions, confirmations and completed actions. Client source, messages,
records and infrastructure configuration are intentionally absent here.

The production system and this reference are different architectures. In particular,
the two-tenant fixtures here do not assert tenant-filtered retrieval in that private
CRM. The number of registered tools is a code inventory, not an accuracy measure.
No new production database, latency or revenue measurement was performed for this case.

## Decisions made inspectable

1. Parse a strict discriminated tool schema; do not accept extra pricing fields.
2. Check identity, write permission and cart scope before returning a cached result.
3. Load prices and available stock from the server-owned catalog.
4. Require a separate confirmation of the current cart version; expire tickets.
5. Store scoped idempotency results with a payload fingerprint.
6. Commit local effects and replay records atomically, with a unique order constraint.
7. Preserve uncertainty and request human review when the simulated destination
   returns an unknown outcome; a new idempotency key does not grant retry authority.

A successful scenario checks persisted state as well as the API response. Concurrent
checkout tests submit competing requests; restart tests reopen the same database.
These provide bounded evidence about this implementation, not universal guarantees.

## Deliberate simplifications

The planner is scripted. Authentication consists of three public fixture identifiers.
Confirmation represents an independently trusted customer interaction, whose real
channel must be authenticated in a production design. There is no model, embedding
service, vector search, message sender, payment gateway or background worker here.

The simulator and database share one transaction. A real downstream call cannot
share that atomic boundary. A production integration needs a durable operation
identity, provider-supported idempotency where available, state lookup/reconciliation,
limits on retries, and a manual path when the outcome remains unknown. Do not hold
a database write transaction open across a slow provider request.

## Evidence and measurement

The benchmark drives six fixed workflows through ASGI TestClient with isolated
SQLite fixtures. The published JSON describes repetitions, source/dataset hashes,
versions and timing definitions. The deterministic checks are distinct from model
quality evaluations. Local milliseconds should not be used as production SLOs.

I would evaluate a live model with a separate versioned dataset covering tool
selection, argument correctness, refusal boundaries, retrieval support and task
completion, keeping evaluation cases separate from prompt-tuning cases. This
repository does not claim to have run that model evaluation.

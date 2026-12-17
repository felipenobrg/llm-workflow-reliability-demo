# Local development

This is an independent, synthetic reference demo. Never copy production source,
secrets, customer records, message transcripts or deployment configuration into it.
No live model, payment or messaging providers are called. Do not add GitHub CI or hooks.

Run `.venv/bin/python -m pytest -q` and
`.venv/bin/python scripts/benchmark.py --repetitions 20` for relevant changes.
Inspect the browser UI on desktop and mobile. Benchmarks are local deterministic
rule checks, not LLM quality or production latency. Keep those limits visible.
Use SQLite transactions and verify tenant scope before effects or cached replays.
Require independent read-only review before public publication.

---
name: verify-pipeline
description: Run lint, unit tests, and the smoke pipeline, then summarize failures for this repository. Use when validating end-to-end health after changes to agents, prompts, schemas, services, or API routes.
---

# Verify Pipeline

1. Run `ruff check .`.
2. Run `pytest`.
3. If a focused check is needed, run `pytest evals/test_pipeline_smoke.py`.
4. Report failures grouped by lint, unit tests, and smoke pipeline.
5. Prefer concise failure summaries with the exact failing file or node.
6. If prompts or schemas changed, verify the related tests changed too.


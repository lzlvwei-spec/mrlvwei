---
name: add-agent
description: Add a new pipeline agent using the repository template, including prompt, schema, route hooks, orchestrator wiring, and tests. Use when the pipeline grows with a new specialized node or when an existing node is split.
---

# Add Agent

1. Create the new agent module under `agents/`.
2. Add or update the matching schema under `schemas/`.
3. Add a dedicated prompt file under `prompts/`.
4. Wire the node into `agents/orchestrator.py`.
5. Update persistence or outputs handling if a new artifact is emitted.
6. Add at least one agent test and update the smoke test if the node is on the critical path.
7. Keep the new node schema-first and preserve trace and artifact persistence.

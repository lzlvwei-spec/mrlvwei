---
name: generate-schema
description: Generate strict Pydantic schemas and minimal tests from natural-language field descriptions. Use when adding or changing structured contracts under schemas/ and when tests must be updated together.
---

# Generate Schema

1. Read the requested field description and identify the target output shape.
2. Add or update the Pydantic model under `schemas/` with `extra="forbid"` compatibility.
3. Keep fields typed, explicit, and JSON-friendly.
4. Add the smallest test that proves valid construction and catches one invalid case.
5. If the schema change affects API, agent, or eval logic, update those call sites in the same change.
6. When changing existing schemas, also update `evals/test_schemas.py`.


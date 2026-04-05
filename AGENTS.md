# AGENTS.md

## Repo Structure

- `app/`: FastAPI 入口、API 路由、最小 web 占位。
- `agents/`: orchestrator 和 6 个专职 agent。
- `prompts/`: 所有 prompt 文件，禁止硬编码进 Python。
- `business_rules/`: 短剧改编核心规则源。
- `schemas/`: 所有 Pydantic contracts。
- `services/`: 解析、切章、检索、持久化、追踪、OpenAI 适配。
- `workflows/`: 手动运行与节点重跑脚本。
- `evals/` and `tests/`: 规则评估、smoke tests、单元测试。
- `skills/`: repo-local skills。

## Install / Run / Test

```bash
pip install -e .[dev]
uvicorn app.api.main:app --reload
pytest
```

## Definition Of Done

- 改动后的代码有类型标注，且与现有 schema / prompt / service 约束一致。
- 新增或修改的 agent 输出仍然是 schema-first。
- 关键路径至少补一个对应测试，完整链路 smoke test 仍可通过。
- API、orchestrator、持久化、artifact 可追溯性没有被破坏。

## Pre-Commit Checks

- `pytest`
- `pytest evals/test_pipeline_smoke.py`
- `ruff check .`

## Do Not

- 不要把整本小说一次性塞进单一 prompt。
- 不要把 prompt 内容硬编码到 Python 源码。
- business_rules/ 是短剧改编核心规则源。修改 commercial_adapter、episode_planner、script_writer、qa_growth 时，必须优先读取这些规则文件，禁止把规则硬编码进 Python 或 prompt。
- 不要绕过 Pydantic schema 直接传递无约束字典。
- 不要删除 trace、retry、artifact 落库逻辑。
- 不要提交真实密钥或 `.env`。
- 不要在未同步测试的情况下修改 `prompts/` 或 `schemas/`。

## Prompt And Schema Change Rule

- 修改 `prompts/` 时，至少同步更新一个对应测试或 smoke expectation。
- 修改 `schemas/` 时，必须同步更新 `evals/test_schemas.py` 与受影响的 agent / API / smoke tests。
- 如果 schema 字段变化影响 artifact 结构，必须同步更新持久化与 outputs API。

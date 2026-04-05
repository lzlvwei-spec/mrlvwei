# Current Pipeline Status

## 当前系统能做什么

- 读取 `business_rules/` 下的规则文件
- 为每次 run 生成 `resolved_business_rules.json`
- 跑完整流水线：
  - `novel_ingest`
  - `ip_decomposer`
  - `project_evaluator`
  - `commercial_adapter`
  - `episode_planner`
  - `script_writer`
  - `qa_growth`
- 自动推荐 40 / 60 / 80 / 100 集中的最合适档位
- 也支持手动指定 40 / 60 / 80 / 100 集
- 生成对应集数的分集卡
- 生成前 10 集剧本
- 输出质量评估和增长建议
- 保存 trace、数据库记录和本地 artifacts
- 用多个样例小说做回归验证
- `commercial_adapter` 已支持切换到真实模型调用模式

## 当前系统不能做什么

- 还没有接入真实 OpenAI Responses API / Agents SDK 运行时
- 还不能保证内容质量达到真实商业生产水准
- 还不能自动生成镜头脚本、视频、TTS、数字人
- 还不能自动判断“能不能爆”
- `novel_ingest` 和 `ip_decomposer` 还没有深度使用 business rules
- 除了 `commercial_adapter` 之外，其它 agent 还没有切到真实模型调用

## 当前每个产物文件的作用

- `resolved_business_rules.json`
  本次运行真正使用的规则快照
- `project_evaluator.json`
  前置评估结果，包含 AFS、HPS、推荐题材、推荐集数和 go/no-go
- `novel_ingest.json`
  原文解析、章节、source map、元数据
- `ip_decomposer.json`
  人物、关系、事件、hooks、payoffs、可删支线
- `commercial_adapter.json`
  商业化改编策略，以及推荐集数方案
- `episode_planner.json`
  按最终有效集数生成的分集规划
- `script_writer.json`
  前 10 集剧本
- `qa_growth.json`
  规则驱动的质量评估、修复建议、增长建议
- `run_summary.md`
  一次 run 的总览摘要

## 当前属于什么阶段

当前系统属于：

**规则驱动流水线 V2 基线**

特点是：

- 链路已闭环
- 产物可追溯
- 规则已接入 5 个核心生产节点
- 已支持动态集数规划
- 有回归验证入口
- `commercial_adapter` 已支持真实模型模式
- 但内容生成仍以 heuristic / mock 为主

## 下一阶段建议

最推荐的下一步：

### 先接入真实模型调用的 `commercial_adapter`

原因：

- 它最靠前
- 现在已经接了规则和集数评估
- 它一旦变强，后面的分集和剧本都会一起受益

之后建议顺序：

1. `commercial_adapter`
2. `episode_planner`
3. `script_writer`
4. `qa_growth`

## 2026-04-04 incremental status

- `commercial_adapter` supports real model mode
- `episode_planner` supports real model mode
- Both still keep schema validation, artifact output, traceability, and heuristic fallback
- `script_writer` and `qa_growth` are still heuristic / mock

## 2026-04-04 model switching status

- The system now has a unified model registry
- Default model can be switched by model name only
- Current supported model names:
  - `deepseek-reasoner`
  - `doubao-seed-2-0-pro-260215`
- Switching is available from:
  - `GET /settings/models`
  - `POST /settings/models/select`
  - `/web`
- If the target model has no configured API key, switching is blocked and the old model remains active

## 2026-04-04 console and prompt status

The project now has a usable Chinese control console on:

- `/web`

What the console can already do with real backend integration:

- switch model by model name
- upload a novel file
- start a full pipeline run
- start an evaluate-only run
- rerun from a selected node
- read run history
- read current run traces and artifacts
- read prompt files from `prompts/*.md`
- save prompt files back to `prompts/*.md`

What is still intentionally minimal:

- visual design is functional first, not polished
- prompt restore-default is still placeholder only
- prompt freshness is estimated by timestamps, not full prompt version management

## 2026-04-04 readable results and export status

The system now has a readable-result layer on top of the existing JSON artifacts.

What changed:

- raw JSON artifacts are still preserved
- the web console now defaults to readable Chinese results
- raw JSON is moved into a secondary technical-details area
- `script_writer.json` now has a readable script-document presentation
- major artifacts now support formatted download output

Current export support:

- `script_writer.json`
  - `docx`
  - `md`
  - `txt`
- `episode_planner.json`
  - `md`
  - `txt`
- readable summaries for other major artifacts
  - `md`
  - `txt`

Current backend entry points:

- `GET /runs/{run_id}/outputs/{artifact_name}/readable`
- `GET /runs/{run_id}/outputs/{artifact_name}`
- `GET /runs/{run_id}/outputs/{artifact_name}/download?format=docx|md|txt`

## 2026-04-04 Claude integration and registry management

- Claude is now registered in the unified model registry:
  - `claude-sonnet-4-6`
- The current built-in switchable model names are now:
  - `deepseek-reasoner`
  - `doubao-seed-2-0-pro-260215`
  - `claude-sonnet-4-6`
- The shared provider adapter still owns all provider routing logic.
- The Chinese console now supports registry maintenance in addition to model switching.

Backend entry points:

- `GET /settings/models`
- `POST /settings/models/select`
- `POST /settings/models/register`
- `DELETE /settings/models/{model_name}`

Console capability added on `/web`:

- load an existing model item into a form
- add a new model item
- update an existing model item
- delete a non-current model item

Guardrail:

- if a model has no configured API key, it can exist in the registry
- but it cannot be activated as the current default model

## 真跑 / 假跑状态说明

当前系统已经支持把下面几件事拆开看：

- `selected_model_name`
  当前选中的模型名
- `actual_model_called`
  是否真的调用了外部模型
- `actual_model_id`
  真实调用的模型名
- `generation_mode`
  是启发式、真实模型，还是模型失败后回退
- `token_usage`
  真实 token 消耗
- `full_text_processing_status`
  全文完整处理、部分处理、未完成
- `run_quality_level`
  快速预览还是正式生产

这意味着：

- 页面上看到“模型名”不代表已经真实调模
- 页面上看到“completed”也不代表已经达到正式生产标准

## 正式生产门槛

系统现在支持两种运行目标：

- `preview_run`
- `production_run`

其中 `production_run` 只有同时满足以下条件才算合格：

- 全文逐块处理完成
- 关键节点真实调用模型
- token usage 非 0
- 无关键 fallback

如果不满足，系统会明确标成：

- `run_quality_level = preview_run`
- `quality_gate_passed = false`
- `quality_gate_message = 不合格正式运行：...`

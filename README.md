# drama-agent-factory

这是当前已经固化的“规则驱动流水线 V2 基线”说明书。

这套系统当前重点不是追求内容最强，而是先把下面这条链路跑通、留痕、可复查、可回归验证：

`business rules -> resolved rules -> project_evaluator -> commercial_adapter -> episode_planner -> script_writer -> qa_growth`

## 现在这套系统已经做到什么程度

当前系统已经打通这条规则驱动链路：

1. 从 `business_rules/` 读取规则文件
2. 为每次运行生成 `resolved_business_rules.json`
3. `project_evaluator` 先判断“适不适合改、值不值得改”
4. `commercial_adapter` 按规则生成改编策略，并承接推荐题材和推荐集数
5. `episode_planner` 按最终有效集数生成分集卡
6. `script_writer` 按规则和 style guide 生成前 10 集剧本
7. `qa_growth` 按规则做质检和增长建议

## 新增前置评估：先判断值不值得改

现在系统在正式进入改编前，会先产出一份 `project_evaluator.json`。

这一步主要回答 3 个问题：

- 这部小说适不适合改成短剧
- 改出来有没有较强爆款潜力
- 更适合走什么题材和多少集

它会输出 3 层结果：

- `hard_gate_result`
  先看有没有明显不适合进入完整改编的硬伤
- `adaptation_fit_score`
  也就是 AFS，100 分制，重点看“适不适合被短剧化改编”
- `hit_potential_score`
  也就是 HPS，100 分制，重点看“改完以后有没有更强爆款潜力”

简单理解：

- AFS 更像“能不能改得顺”
- HPS 更像“改完以后能不能更容易爆”

最终系统会给出：

- `go`
  适合直接进入后续改编流水线
- `conditional_go`
  可以改，但要带着明确风险继续
- `no_go`
  当前不建议直接进入完整改编

说明：

- 当结果是 `go` 或 `conditional_go` 时，系统会继续进入 `commercial_adapter -> episode_planner -> script_writer -> qa_growth`
- 当结果是 `no_go` 时，系统会先停在前置评估阶段，避免继续浪费改编成本
- `recommended_episode_count` 不再只是展示用建议，而会真正影响后续流程：
  - `commercial_adapter` 会承接这次推荐集数和推荐理由
  - `episode_planner` 会按实际推荐集数生成 40 / 60 / 80 / 100 对应数量的分集卡
  - `qa_growth` 会按实际集数和对应模板做质检，不再默认隐含按 100 集判断

## 重要变化：系统不再默认固定 100 集

现在系统支持两种模式：

- `target_length = "auto"`
  系统自动判断更适合做 40 / 60 / 80 / 100 集中的哪一档
- `target_length = 40 / 60 / 80 / 100`
  你手动指定集数，系统照这个集数跑

也支持显式写：

- `planning_mode = "auto"`
- `planning_mode = "manual"`

如果你不写，系统会这样理解：

- `target_length = "auto"` 就是自动模式
- `target_length = 40/60/80/100` 就是手动模式

## auto 模式怎么判断一部小说该做多少集

系统当前会综合这些因素做结构化评估：

- 主线数量
- 辅线数量
- 高价值事件数量
- payoff 密度
- hook 密度
- 设定复杂度
- 是否存在明显注水风险

`commercial_adapter.json` 里现在会看到一块 `episode_count_plan`，里面至少有：

- `recommended_episode_count`
- `episode_count_candidates`
- `episode_count_reasoning`
- `story_scope_score`
- `payoff_density_score`
- `complexity_score`
- `sustainable_hook_score`
- `padding_risk_score`

同时你也会在 `commercial_adapter.json` 里看到 `project_evaluation_summary`，里面会把：

- `go_no_go`
- `recommended_episode_count`
- `episode_count_reasoning`

继续往后传。

简单理解就是：

- 素材短、主线少、事件不够撑长线时，系统更倾向 40 集
- 有一条强主线、1 到 2 条可用辅线、hook 和 payoff 能撑中段时，更倾向 60 集
- 题材更能拉长、事件和反转供给更稳时，更倾向 80 集
- 只有在体量、复杂度、反转供给都够、而且注水风险不高时，才会建议 100 集

## 什么情况下适合 40 / 60 / 80 / 100 集

### 40 集

适合：

- 原作篇幅短
- 主线很集中
- 高价值事件数量有限
- 拉长很容易注水

### 60 集

适合：

- 有一条很强的主线
- 有 1 到 2 条还能用的辅线
- 中段还能持续提供反转和付费点

### 80 集

适合：

- 主线和关系线都比较完整
- 事件和 hook 供给明显更稳
- 题材适合持续反转和持续拉扯

### 100 集

适合：

- 原作体量明显更大
- 多条线都能稳定供给冲突
- payoff 和 hook 密度足够高
- 明显不会因为拉长而变成注水

## 每个 agent 现在实际用了哪些规则

### `project_evaluator`

当前已使用：

- `project_evaluation` 里的 hard gates
- AFS 权重
- HPS 权重
- 动态集数候选区间
- 当前已解析的 `subgenre` 规则

当前体现方式：

- `hard_gate_result`
- `adaptation_fit_score`
- `hit_potential_score`
- `recommended_subgenre`
- `recommended_episode_count`
- `episode_count_candidates`
- `go_no_go`
- `rule_trace`

### `commercial_adapter`

当前已使用：

- 选中的 `subgenre` 规则
- `character_functions`
- `payoff_taxonomy`
- `project_evaluator` 给出的推荐题材和推荐集数
- 已支持切换到真实模型调用生成 `AdaptationStrategy`

当前体现方式：

- `short_drama_subgenre`
- `frontloaded_payoffs`
- `monetization_beats`
- `episode_count_plan`
- `project_evaluation_summary`
- `rule_trace`

### `episode_planner`

当前已使用：

- `season_templates`
- `payoff_taxonomy`
- 当前 `subgenre` 的 `mandatory_elements`
- 当前 `subgenre` 的 `frontload_payoffs`
- 最终有效集数

当前体现方式：

- 不再默认固定 100 集
- 会按 40 / 60 / 80 / 100 之一生成对应数量分集卡
- `paywall_candidate` 分布
- `planning_flags`
- `rule_trace`

### `script_writer`

当前已使用：

- `style_guide_short_drama`
- `character_functions`
- 当前 `subgenre` 的 tone
- `EpisodeCards[1..10]`
- adaptation summary

当前体现方式：

- 台词更短更直接
- 2 到 3 人冲突场优先
- 场尾 `exit_hook`
- `writing_flags`
- `rule_trace`

### `qa_growth`

当前已使用：

- `qa_thresholds`
- `payoff_taxonomy`
- 当前 `subgenre` 节奏规则
- `style_guide_short_drama`
- `EpisodeCards`
- 前 10 集剧本

当前体现方式：

- 评分项更明确
- `issues` / `fixes`
- 标题建议、切片点、重点集推荐
- `rule_trace`

### `novel_ingest` 和 `ip_decomposer`

当前状态：

- 还没有深度接入 `business_rules`
- 仍以解析、切章节、启发式拆解为主

## 当前仍属于 heuristic / mock 的部分

下面这些部分虽然已经能跑、能验证，但还不是最终的“真实模型生产版”：

- `novel_ingest`：题材识别、人物候选提取仍以规则和启发式为主
- `ip_decomposer`：人物、关系、事件、hooks、payoffs 提取仍以启发式为主
- `commercial_adapter`：默认仍是 heuristic 模式，但已经支持切换到真实模型调用
- `episode_planner`：已按规则排节奏，但仍是程序化规划
- `script_writer`：已按规则写短剧化剧本，但仍是 mock 剧本
- `qa_growth`：已按规则质检，但仍是规则驱动评估
- 当前只有 `commercial_adapter` 具备真实模型模式，其它 agent 仍未切到真实模型调用

## 最简单的使用方法

如果你不懂代码，按下面做就可以。

### 1. 打开 PowerShell

```powershell
cd D:\codex\drama-agent-factory
```

### 2. 启动 API

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.api.main:app --reload
```

启动成功后，浏览器打开：

```text
http://127.0.0.1:8000/docs
```

### 可选：启用 `commercial_adapter` 真实模型模式

默认情况下，系统仍然使用更稳定、可测试的 `heuristic` 模式。

如果你想让 `commercial_adapter` 真正调用模型生成改编策略，需要先准备：

- `DAF_OPENAI_API_KEY`
- 可选的 `DAF_OPENAI_BASE_URL`
- 把 `DAF_COMMERCIAL_ADAPTER_GENERATION_MODE` 改成 `model`

最简单的临时启用方式：

```powershell
$env:DAF_OPENAI_API_KEY="你的 OpenAI API Key"
$env:DAF_COMMERCIAL_ADAPTER_GENERATION_MODE="model"
.\.venv\Scripts\python.exe -m uvicorn app.api.main:app --reload
```

如果你想在模型调用失败时仍然自动回退到稳定模式，可以保留默认配置：

```powershell
$env:DAF_COMMERCIAL_ADAPTER_MODEL_FALLBACK_TO_HEURISTIC="true"
```

验证是否真的启用了模型模式：

- 跑完后打开 `commercial_adapter.json`
- 看 `rule_trace` 里是否出现：
  - `generation_mode=model`
  - `strategy_source=model`

### 3. 上传小说

默认样例文件：

```text
D:\codex\drama-agent-factory\data\samples\sample_novel.txt
```

在页面里先用：

- `POST /novels/upload`

### 4. 启动完整 pipeline

自动模式示例：

```json
{
  "novel_id": "这里填上传后返回的 novel_id",
  "target_length": "auto",
  "generate_scripts": true
}
```

手动指定 80 集示例：

```json
{
  "novel_id": "这里填上传后返回的 novel_id",
  "target_length": 80,
  "generate_scripts": true
}
```

### 5. 查看产物

用这些接口查看结果：

- `GET /runs/{run_id}`
- `GET /runs/{run_id}/outputs`
- `GET /runs/{run_id}/outputs/{artifact_name}`

最关键的产物文件：

- `resolved_business_rules.json`
- `project_evaluator.json`
- `commercial_adapter.json`
- `episode_planner.json`
- `script_writer.json`
- `qa_growth.json`

## data/samples 里的多样例组织方式

现在 `data/samples/` 已经预留了 3 类常用样例目录：

- `D:\codex\drama-agent-factory\data\samples\urban_sweet\`
  现言甜宠
- `D:\codex\drama-agent-factory\data\samples\family_ethics\`
  家庭伦理
- `D:\codex\drama-agent-factory\data\samples\urban_reverse\`
  逆袭 / 身份反转

目录里已经放了最小样例文本，你也可以自己替换成新的小说文件。

## 以后怎么自己换小说做回归

### 方法 1：直接换成你自己的文件

你可以把任意新的 `.txt` / `.md` / `.docx` / `.pdf` 小说放到：

```text
D:\codex\drama-agent-factory\data\samples\
```

也可以放到上面那 3 个题材目录里。

### 方法 2：按题材目录放置

如果你想让回归结果更容易看懂，建议按题材放：

- 甜宠放到 `urban_sweet/`
- 家庭伦理放到 `family_ethics/`
- 逆袭反转放到 `urban_reverse/`

说明：

- 如果样例文件放在和规则同名的目录里，比如 `family_ethics/`
- 回归脚本会把这个目录名当作本次运行的题材提示
- 如果目录名不匹配任何规则，就还是走系统原来的 heuristic 选择

## 一次回归验证怎么跑

### 跑全部样例

默认就是自动集数模式：

```powershell
cd D:\codex\drama-agent-factory
.\.venv\Scripts\python.exe workflows\run_regression.py
```

### 只跑某一类样例

```powershell
cd D:\codex\drama-agent-factory
.\.venv\Scripts\python.exe workflows\run_regression.py --sample D:\codex\drama-agent-factory\data\samples\family_ethics
```

### 指定手动 80 集跑回归

```powershell
cd D:\codex\drama-agent-factory
.\.venv\Scripts\python.exe workflows\run_regression.py --sample D:\codex\drama-agent-factory\data\samples\family_ethics --target-length 80
```

## 回归结果会输出什么

每个样例至少会输出这些信息：

- `run_id`
- 请求的是 `auto` 还是手动集数
- 实际采用了多少集
- 系统推荐多少集
- 选中的 `subgenre`
- 是否生成了 `resolved_business_rules.json`
- 是否生成了 `commercial_adapter.json`
- 是否生成了对应数量的 `episode cards`
- 是否生成了前 10 集剧本
- 是否生成了 `qa_growth.json`
- 是否通过 `basic_checks_passed`

回归结果会保存到：

```text
D:\codex\drama-agent-factory\data\regression\
```

## 回归通过的标准

一次样例回归算通过，至少要满足：

- run 状态是 `completed`
- `resolved_business_rules.json` 存在且非空
- `commercial_adapter.json` 存在
- `episode_planner.json` 存在，且 `episode_cards` 数量等于最终实际集数
- `script_writer.json` 存在，且前 10 集剧本已生成
- `qa_growth.json` 存在
- `basic_checks_passed = true`

## 当前各产物文件的作用

- `resolved_business_rules.json`
  本次运行实际使用的规则快照
- `project_evaluator.json`
  前置评估结果，说明是否建议进入正式改编、推荐题材和推荐集数
- `novel_ingest.json`
  小说解析结果、章节、source map、基础元数据
- `ip_decomposer.json`
  人物、关系、事件、hooks、payoffs、可删支线
- `commercial_adapter.json`
  商业化改编策略，以及推荐集数方案
  在真实模型模式下，`AdaptationStrategy` 会由模型生成
- `episode_planner.json`
  按最终有效集数生成的分集卡
- `script_writer.json`
  前 10 集剧本
- `qa_growth.json`
  规则驱动的质检与增长建议
- `run_summary.md`
  本次 run 的简要摘要

## 文件保存在哪里

上传的小说：

```text
D:\codex\drama-agent-factory\data\storage\novels\<novel_id>\
```

生成的产物：

```text
D:\codex\drama-agent-factory\data\storage\artifacts\<run_id>\
```

数据库：

```text
D:\codex\drama-agent-factory\data\drama_agent_factory.db
```

## 当前阶段的定位

这套系统现在属于：

**规则驱动、结构化、可回归验证、支持动态集数规划的 V2 基线阶段**

换句话说：

- 规则链已经闭环
- 产物已经可追溯
- 回归入口已经可重复使用
- 测试已经覆盖关键链路
- 系统已经能自动判断更适合做多少集
- `commercial_adapter` 已支持真实模型调用模式
- 但核心内容生成仍以 heuristic / mock 为主
- 当前只有 `commercial_adapter` 可以切到真实模型调用，其它 agent 还没有切

## 下一阶段建议

如果下一步开始接入真实模型调用，最适合先从：

- `commercial_adapter`

开始。

原因很简单：

- 它在内容生产链路最前面
- 现在已经吃到了规则快照和集数评估逻辑
- 它一旦变强，后面的分集、剧本、质检都会一起受益

## 2026-04-04 Update: episode_planner real model mode

- `episode_planner` now also supports two modes:
  - `heuristic` (default, stable baseline)
  - `model` (real model generation with schema validation)
- In `model` mode, `episode_planner` reads:
  - adaptation summary
  - character function map
  - revenue beat plan
  - resolved business rules summary
  - effective episode count
- Model output is still validated against `EpisodePlannerOutput`.
- If model mode fails, the system can fall back to heuristic mode through config.

### How to enable episode_planner real model mode

```powershell
$env:DAF_OPENAI_API_KEY="your OpenAI API key"
$env:DAF_EPISODE_PLANNER_GENERATION_MODE="model"
.\.venv\Scripts\python.exe -m uvicorn app.api.main:app --reload
```

Optional fallback control:

```powershell
$env:DAF_EPISODE_PLANNER_MODEL_FALLBACK_TO_HEURISTIC="true"
```

How to confirm it really ran in model mode:

- Open `episode_planner.json`
- Check `rule_trace`
- You should see:
  - `generation_mode=model`
  - `plan_source=model`

### Current agent status

- `commercial_adapter`: supports real model mode
- `episode_planner`: supports real model mode
- `novel_ingest`: heuristic / mock
- `ip_decomposer`: heuristic / mock
- `script_writer`: heuristic / mock
- `qa_growth`: heuristic / mock

## 2026-04-04 Update: model registry and model-name switching

- The system now supports switching the current default model by model name only.
- You no longer need to manually change provider, base URL, or code when switching between supported models.
- Current registered models:
  - `deepseek-reasoner`
  - `doubao-seed-2-0-pro-260215`

### What changed

- A unified model registry now stores:
  - model name
  - provider
  - base URL
  - which API key env var it needs
  - whether it supports structured output
  - whether it supports reasoning
- The running system reads one global current default model name.
- `commercial_adapter` and `episode_planner` real model mode both use that current default model.

### How to configure API keys

Set the API key once for each provider you want to use:

```powershell
$env:DAF_DEEPSEEK_API_KEY="your DeepSeek API key"
$env:DAF_ARK_API_KEY="your Volcengine / Doubao API key"
```

You can also put them in `.env`:

```dotenv
DAF_DEEPSEEK_API_KEY=your-deepseek-key
DAF_ARK_API_KEY=your-doubao-key
```

### How to switch model

Option 1: open the minimal web console

```text
http://127.0.0.1:8000/web
```

You will see:

- current model name
- available model list
- whether the required API key is configured
- a dropdown to switch the current default model

Option 2: call the API directly

```text
GET /settings/models
POST /settings/models/select
```

Example:

```json
{
  "model_name": "doubao-seed-2-0-pro-260215"
}
```

### Important validation rule

- If the target model does not have its required API key configured, the switch is rejected.
- The system will return:
  - `未配置 API key，无法启用该模型`
- In that case, the current default model is not changed.

### Current default model

- The registry default is `deepseek-reasoner`.
- You can change it at runtime from:
  - `/web`
  - `POST /settings/models/select`

### How model-name matching works

When you choose a model name, the system automatically looks it up in the model registry and gets:

- which provider it belongs to
- which base URL to call
- which API key env var to read
- whether it supports structured output / reasoning

So in daily use, you only need to think about the model name.

## 2026-04-04 Chinese Console Update

Open this page after starting the API:

```text
http://127.0.0.1:8000/web
```

This page is now a real Chinese control console connected to the existing backend. It does not create a second system.

What is already live:

- Model switching
  - `GET /settings/models`
  - `POST /settings/models/select`
- Upload and run
  - `POST /novels/upload`
  - `POST /runs`
  - `POST /runs/{run_id}/rerun`
  - supports:
    - full pipeline
    - evaluate only
    - rerun from a selected node
    - auto episode count
    - manual 40 / 60 / 80 / 100
- Prompt management
  - `GET /settings/prompts`
  - `GET /settings/prompts/{prompt_name}`
  - `PUT /settings/prompts/{prompt_name}`
  - saves directly back to `prompts/*.md`
- Run history
  - `GET /runs/history`

Main console areas now included on `/web`:

- overview
- model switcher
- execution actions
- pipeline navigation
- agent Chinese mapping
- artifact center
- run history
- prompt management

What is real backend integration now:

- switching by model name
- uploading novels
- starting runs
- evaluation-only runs
- rerunning a selected node
- reading run status and outputs
- reading and saving prompt files

What is still baseline-level:

- prompt restore-default is still a placeholder
- operator notes are saved, but not deeply consumed by generation logic yet
- “did this run use the latest prompt?” is currently a simple timestamp comparison, not a full prompt versioning system

## 2026-04-04 可读版结果与导出

前端现在默认不再把原始 JSON 直接扔给普通人员看，而是优先展示“整理后的中文结果”。

打开：

```text
http://127.0.0.1:8000/web
```

在“产物中心”里：

- 默认看到的是整理后的中文结果
- 原始结构化结果被收进“技术详情：查看原始结构化结果”
- 剧本结果默认直接按中文剧本格式在线阅读
- 每个主要产物都可以下载整理后的文档版本

当前已经支持的可读版重点产物：

- `project_evaluator.json`
  - 立项结论、适改评分、爆款潜力评分、推荐题材、推荐集数、优势、风险、简明结论
- `commercial_adapter.json`
  - 项目定位、核心卖点、目标受众、题材方向、主关系引擎、主情绪循环、保留/删改、前置爽点、付费节奏、制作约束
- `episode_planner.json`
  - 全季规划摘要、节奏阶段划分、前 10 集重点、付费节点、中文分集大纲表
- `script_writer.json`
  - 默认直接显示标准中文短剧剧本
- `qa_growth.json`
  - 质量评分、主要问题、修复建议、标题建议、切片建议、重点集推荐

新增 API：

- `GET /runs/{run_id}/outputs/{artifact_name}/readable`
  - 获取某个产物的用户可读版
- `GET /runs/{run_id}/outputs/{artifact_name}`
  - 获取某个产物的原始结构化结果
- `GET /runs/{run_id}/outputs/{artifact_name}/download?format=...`
  - 下载整理后的文档

当前导出能力：

- `script_writer.json`
  - `docx`
  - `md`
  - `txt`
- `episode_planner.json`
  - `md`
  - `txt`
- 其他已整理产物
  - `md`
  - `txt`

剧本导出后的文件名默认会尽量中文化，例如：

```text
《项目名》_前10集剧本.docx
```

## 2026-04-04 Claude and model-registry management update

- Claude has now been added into the same model-name switching system.
- Current built-in registered model names:
  - `deepseek-reasoner`
  - `doubao-seed-2-0-pro-260215`
  - `claude-sonnet-4-6`
- The provider adapter still stays centralized. Agents do not know provider details directly.

### Claude configuration

Set the Anthropic API key with:

```powershell
$env:DAF_ANTHROPIC_API_KEY="your Anthropic API key"
```

Or in `.env`:

```dotenv
DAF_ANTHROPIC_API_KEY=your-anthropic-key
```

### New model registry management capabilities

The system now supports not only switching models, but also maintaining the model registry itself.

New backend APIs:

- `GET /settings/models`
- `POST /settings/models/select`
- `POST /settings/models/register`
- `DELETE /settings/models/{model_name}`

What these do:

- `GET /settings/models`
  - list all registered models
  - show the current default model
  - show whether each model already has its API key configured
- `POST /settings/models/select`
  - switch the current default model by model name
- `POST /settings/models/register`
  - add a new model item or update an existing one
- `DELETE /settings/models/{model_name}`
  - remove a non-current model item from the registry

### Chinese console support

Open:

```text
http://127.0.0.1:8000/web
```

In the “模型切换区” you can now do two things:

- switch the current default model
- maintain model registry items

The page now shows:

- current default model name
- available model list
- whether each model has API key configured
- a real form for adding / updating / deleting model entries

### Important behavior

- If you switch to a model without its required API key configured, the switch is rejected.
- The message stays:
  - `未配置 API key，无法启用该模型`
- Adding or deleting model items does not require code edits anymore, as long as the provider type is already supported by the shared adapter.

## 真跑 / 假跑透明化

系统现在会把下面几件事分开记录，不再混在一起：

- `selected_model_name`
  只是这次运行“选中了哪个模型名”
- `actual_model_called`
  表示这个节点有没有真的把请求发到外部模型
- `actual_model_id`
  如果真的调了模型，这里记录实际调用的是哪个模型
- `generation_mode`
  明确区分 `heuristic`、`model`、`model_fallback_to_heuristic`
- `token_usage`
  记录真实 token 用量
- `full_text_processing_status`
  明确区分 `complete`、`partial`、`not_completed`

重要提醒：

- 选中的模型名，不等于真的已经调用模型
- 前端和 `run_summary.md` 现在都会直接显示“是否真实调模”“全文处理状态”“是否发生 fallback”

## preview_run 和 production_run 的区别

现在运行模式分成两类：

- `preview_run`
  用来快速预览结构和方向，允许启发式结果，允许部分处理，不能假装成正式生产
- `production_run`
  只有满足正式门槛，才会被标记为正式生产

`production_run` 必须同时满足：

- 全文逐块处理完成
- 关键节点真实调用模型
- token usage 不为 0
- 没有关键 fallback

如果你发起的是 `production_run`，但实际没有满足这些条件，系统会：

- 继续把 run 跑完
- 但最终明确标记为“不合格正式运行”
- `run_quality_level` 会回落为 `preview_run`
- `quality_gate_message` 会直接写清楚为什么不合格

# 全栈 Canvas 工作台与架构升级蓝图

> 规划日期：2026-11-28
> 适用范围：`frontend/`（React 19 + Vite + TypeScript + Tailwind CSS）与 `backend/`（FastAPI + SQLAlchemy 2.0 Async + Celery + Redis）
> 文档定位：在 `/grill-me` 需求对齐后沉淀的全局设计与实施蓝图；各 Milestone 落地时需同步更新 `docs/api-contract.md` 与 `AGENTS.md`。

---

## 1. 决策总览（已确认选型）

| 决策维度 | 最终选型 | 核心设计要点 |
| :--- | :--- | :--- |
| **UI/UX 主范式** | **方案 A：Canvas 双栏共创工作台** | 详情页重构为左窄右宽可拖拽双栏（左栏 ~35% 过程流 + 持久化对话，右栏 ~65% 主文档画布 + 产物切换 + 浮动 TOC + 版本 Diff + 引用溯源）。 |
| **全站视觉与入口** | **风格 A：Claude / Linear 式极简编辑工作台** | 可折叠双态侧边栏（顶部「新建报告」+「最近报告」直达列表）；创建页改为居中 Prompt 指挥框与模式胶囊；柔和纸感浅色 / 精致暗黑双主题。 |
| **Canvas 交互与 HITL** | **L2 完整共创** | 大纲生成后支持暂停审核与结构化微调（HITL）+ 文档划词局部改写 + 手动编辑保存新版本 + 版本前后 Diff 对比。 |
| **HITL 默认策略** | **默认开启「大纲确认」，提供快捷跳过** | 创建框默认启用「大纲确认」，附带「全自动直出」快捷开关；`edit`（原稿精修）模式自动跳过大纲确认门。 |
| **实时通信与异步化** | **Redis Pub/Sub + FastAPI SSE 全量实时流** | 事件实时推送 + 写作/划词改写 Token 级流式吐字 + `/chat` 与 `/rerun` 异步化并持久化对话历史；本地无 Redis 时自动降级进程内内存广播。 |
| **编排引擎架构** | **演进自研轻量 DAG**（`backend/pipeline/`） | 补拓扑层 `asyncio.gather` 并发 + `awaiting_approval` 断点恢复 + 质检反思回环 + Worker 启动孤儿任务兜底，零摩擦复用现有 `SkillPool` / 外置 `SKILL.md` / SQLAlchemy 模型。 |
| **核心功能升级（5+1 项）** | 1. 真·深度研究与引用溯源（DeepSeek Search + Fetch）<br>2. 质检自动修订闭环与评分卡<br>3. 4 种报告模式真正差异化落地<br>4. 交互式图表与沙箱图表自动嵌入<br>5. 分章节长文撰写引擎<br>6. DeepSeek 流式客户端与 Token 消耗透明 | 详见第 4.5 节（全链路统一使用 DeepSeek 作为 LLM、WebSearch 与 WebFetch 提供方）。 |

---

## 2. 现状诊断基线（代码级问题索引）

基于当前仓库实测，以下结构性瓶颈是本次升级的直接动因：

| 模块 | 现有位置 | 问题与影响 |
| :--- | :--- | :--- |
| **详情页空间倒置** | `frontend/src/pages/ReportDetail.tsx` (`grid-cols-[300px_minmax(0,1fr)_360px]`) | 核心阅读区「产物预览」被压缩在右侧 360px 窄栏内；`ReportInfoPanel` 的步骤概览与中栏 `StepTimeline` 重复；桌面端固定三栏缺少响应式适配。 |
| **Markdown 排版缺失** | `frontend/src/components/report/ArtifactPreview.tsx`、`frontend/tailwind.config.js` | 使用了 `prose prose-sm` 类名，但未安装 `@tailwindcss/typography`（类名无效），也未配置 `remark-gfm`、代码高亮、目录 TOC、版本 Diff 与图表渲染。 |
| **对话编辑同步阻塞且无持久化** | `frontend/src/components/report/ChatComposer.tsx`、`backend/services/chat_orchestrator.py` | 对话历史仅存于前端 `useState` 局部态，刷新即失；`POST /api/reports/{task_id}/chat` 与 `/rerun/{step_id}` 为同步长耗时请求，无流式反馈且存在断连隐患。 |
| **DAG 实为串行且事件延迟落库** | `backend/pipeline/executor.py` | `execute()` 采用串行 `for` 循环，未对无依赖节点（如 `outline_plan` 与 `research_collect`、`quality_check` 与 `export_files`）并行调度；`_persist_tool_events` 在整步完成后才批量写库，前端 3s 轮询期间长期空白。 |
| **4 种生成模式空转** | `backend/pipeline/planner.py`、`frontend/src/pages/NewReport.tsx` | 虽定义 `generate / template / reference / edit` 四种模式且 `ReportTask` 已有 `template_file_id` 字段，但 `PipelinePlanner.plan()` 未读取 `task.mode`，全部走同一条固定 8 步链路。 |
| **伪网页深读** | `backend/skills/adapters/research_collect.py` | `read_url` 工具事件仅复用搜索返回的 200 字以内 snippet，未真正抓取网页正文，且未按大纲章节深入检索与结构化落库引用来源。 |
| **质检查而不改** | `backend/skills/adapters/quality_review.py`、`backend/workers/report_worker.py` | `QualityReviewSkill` 计算 5 维评分和 `PASS / NEEDS_REVISION`，但 `report_worker.py` 仅打印一行日志，既无自动回炉修订闭环，也无前端结构化评分卡展示。 |
| **沙箱附件与图表断链** | `backend/skills/adapters/data_analyze.py`、`backend/tools/code_executor.py` | 附件目录未挂载入 Docker 沙箱；生成图表仅记录路径，未复制至静态资源目录并自动嵌入最终 Markdown/PDF/DOCX 报告中。 |
| **单次长文生成深度受限** | `backend/skills/adapters/report_draft.py` | `ReportDraftSkill` 在单次 LLM 调用中生成整篇初稿，长报告容易出现篇幅不足或细节被稀释。 |

---

## 3. UI/UX 设计规范（Claude / Linear 极简工作台 + Canvas 双栏）

### 3.1 色彩与排版 Token 规划（`frontend/src/index.css` & `frontend/tailwind.config.js`）

沿用现有 CSS 变量 Token 体系与 `darkMode: 'class'`，升级为更适合长文阅读与高频编辑的纸感双主题：

| Token | 浅色模式（纸感工作台） | 深色模式（精致炭黑） | 用途说明 |
| :--- | :--- | :--- | :--- |
| `--background` | 暖灰纸底（近似 `#FAF9F6`） | 深炭黑（近似 `#121316`） | 页面底色，降低长时间阅读刺眼感 |
| `--card`（画布底） | 纯白 `#FFFFFF` | 柔和深灰 `#181A1F` | 右栏文档画布、对话卡片底色 |
| `--foreground` | 深石墨 `#18181B` | 柔白 `#ECEEF2` | 正文排版文字，避免纯黑高反差疲劳 |
| `--primary` | 克制靛蓝/墨蓝（沿用 HSL 主色体系收紧饱和度） | 亮靛蓝 | 关键 CTA、激活态、引用芯片交互高亮 |
| `--border` | 细腻暖灰分割线 | 低对比深灰线 | 面板分隔、可拖拽分隔条、表格线 |
| `--sidebar` | 与画布协调的微灰侧栏（摆脱传统深黑后台割裂感） | 极深侧栏 `#0E0F12` | 可折叠导航栏背景 |

**前端新增排版与渲染依赖规划**（随 Milestone 2–4 引入并同步更新 `AGENTS.md`）：
- `@tailwindcss/typography`：激活真正的长文 `prose` 排版（行距、标题阶梯、列表与引用块间距）。
- `remark-gfm` + 代码高亮插件（如 `rehype-highlight`）：完整支持 GFM 表格、任务列表、删除线与语法高亮。
- `mermaid`：在文档画布内直接渲染流程图、架构图与时序图。
- `diff`（如 `diff` / `react-diff-view` 轻量封装）：支持任意两个 `ArtifactVersion` 的行级增删对比。

### 3.2 全站信息架构与导航（`Sidebar.tsx`）

1. **可折叠双态侧边栏**：支持展开态（`~240px`）与折叠窄轨态（`~56px`），状态持久化至 `uiStore`。
2. **顶部工作区操作**：醒目的「+ 新建报告」主入口按钮，直达居中 Prompt 指挥页。
3. **最近报告直达列表**：侧栏中部直接拉取最近 8–10 条报告标题与状态点（生成中脉冲点 / 待审核琥珀点 / 完成绿点），点击一键切换画布，无需反复跳回列表页。
4. **底部次级导航**：仪表盘、全部报告库、设置；`user.is_admin` 时展示折叠「管理后台」入口；保留主题切换与用户账号区。

### 3.3 创建页重构（`NewReport.tsx`）

从传统竖向长表单改写为 **以意图表达为核心的居中 Prompt 指挥框**：

1. **核心指挥区**：大尺寸自适应文本框聚焦需求描述；报告标题支持**默认由需求自动提炼（或点击展开自定义标题栏）**，降低起步心智负担。
2. **模式胶囊切换条**：置于输入框底部，4 个胶囊清晰呈现策略差异：
   - `深度生成`（`generate`）：全网调研 + 大纲规划 + 分章深写
   - `模板套写`（`template`）：严格遵循指定模板结构填充内容
   - `资料研报`（`reference`）：以附件为核心事实源，严控幻觉
   - `原稿精修`（`edit`）：跳过大纲与调研，直接诊断并润色改写上传稿件
3. **执行策略开关**：默认开启「大纲确认（HITL）」，提供「全自动直出」快捷切换开关（选中 `edit` 模式时自动灰显并跳过）。
4. **附件胶囊条**：支持拖拽上传；在 `template` / `edit` 模式下，每个附件胶囊提供「设为主模板 / 原稿」单选标记，绑定并回传 `template_file_index` 至后端 `template_file_id`。
5. **灵感示例卡片**：输入框下方提供 3–4 个行业/技术研报示例 Prompt，一键填入试跑。

### 3.4 报告详情 Canvas 工作台（`ReportDetail.tsx`）

桌面端采用 **可拖拽分屏双栏**（默认左栏 `34%` / 右栏 `66%`，支持拖动中间分割条调整宽度或一键全屏画布）；窄屏/移动端自动切换为顶部双 Tab（「过程与对话」/「报告画布」）。

- **左栏：执行控制与持久化对话流**
  1. **顶部紧凑状态栏**：标题、`StatusBadge`、当前进度胶囊、累计 Token 消耗摘要、运行中「停止任务」按钮（失败/取消态可重试）。
  2. **可折叠步骤时间线**：合并原左栏重复列表，展示各步骤耗时、模型标签（Pro/Flash）、展开后实时滚动显示 `tool_events`；点击文件类事件可定位右栏对应产物，点击搜索/阅读事件可展开外链与摘录。
  3. **HITL 内嵌提示条**：任务处于 `awaiting_approval` 时，在时间线顶部高亮提示「大纲已就绪，请在右侧审核确认后继续」。
  4. **持久化对话编辑区**：展示 `report_chat_messages` 历史；支持 `@步骤名` 自动补全、快捷指令胶囊、**关联划词引用片段上下文**，以及 SSE 流式回复气泡。

- **右栏：主文档画布（Multi-View Canvas）**
  1. **画布顶部工具栏**：
     - 产物切换器：`最终报告` / `报告大纲` / `资料摘要` / `数据分析` / `评审意见` / `需求解析`
     - 视图模式切换：`阅读` / `编辑` / `Diff 对比` / `质检评分卡` / `引用来源`
     - 操作区：版本选择器（`vN`）+ 导出菜单（PDF / DOCX / 复制 Markdown / 重新导出）
  2. **阅读模式**：
     - 舒适居中排版容器（最大阅读宽度 `~72ch–80ch`）+ 右侧/浮动可折叠 **TOC 大纲目录**（点击平滑锚点跳转）。
     - **文内引用芯片**：`[1]`、`[2]` 渲染为可交互角标，悬停弹出浮动卡片（域名、标题、原文摘录 `fetched_excerpt`、外链直达），点击可定位到「引用来源」视图。
     - **图表与公式渲染**：支持 Mermaid 架构图与结构化交互图表块（Recharts）。
     - **划词局部改写浮窗**：鼠标在正文选中文本片段后，选区上方弹出悬浮条（快捷选项：「精简」「扩写」「更专业」「补充数据」+ 自定义指令输入），提交后仅局部流式替换并生成新版本。
  3. **大纲审核模式（`awaiting_approval`）**：
     - 右栏自动切换至大纲结构化编辑器：支持拖拽或按钮调整章节顺序、增删章节标题与写作要点、或直接切换源码编辑 Markdown，点击主按钮「确认大纲并继续生成」唤醒后续流水线。
  4. **手动编辑 & 版本 Diff 模式**：
     - 编辑模式提供 Markdown 源码编辑器（带保存并生成新版本按钮，`source_type="user_edit"`）；
     - Diff 模式支持任意选定两个历史版本进行逐行红绿对比，并一键恢复至指定版本。

---

## 4. 系统架构与数据/接口契约演进

### 4.1 数据模型增量（向后兼容 `Base.metadata.create_all`）

以下变更完全基于现有 `backend/models/report.py` 扩展，无破坏性字段删除：

1. **任务状态枚举 `TaskStatus`**
   - 新增 `AWAITING_APPROVAL = "awaiting_approval"`（`report_tasks.status` 为 `String(50)`，直接兼容）。
2. **`ReportTask.dag_plan` JSON 扩展字段**
   - `auto_approve: bool`（是否跳过大纲审核门）
   - `paused_after_step: str | None`（当前暂停等待确认的步骤 ID，如 `"outline_plan"`）
   - `revision_count: int`（质检回环已修订次数，上限 `1`）
   - `mode_strategy: str`（记录生效的 mode 策略标识）
3. **新增表 `report_chat_messages`**
   - 字段：`id`, `report_id` (FK CASCADE), `role` (`user | assistant | system`), `content` (Text), `action_type` (`rerun | edit_artifact | edit_final_report | inline_edit | info | none`), `target_step_id`, `target_artifact_id`, `selection_context` (JSON: `{selected_text, before_context, after_context}`), `status` (`pending | streaming | completed | failed`), `result_meta` (JSON), `created_at`。
4. **新增表 `report_sources`**
   - 字段：`id`, `report_id` (FK CASCADE), `citation_index` (int，报告内 `[N]` 编号), `title`, `url` (String/Text), `domain`, `snippet` (Text), `fetched_excerpt` (Text，真实抓取的正文核心摘录), `step_id`, `created_at`。
5. **`ArtifactVersion.source_type` 枚举扩展**
   - 保留原有 `initial_generation / skill_rerun / user_edit / chat_edit / export`，补充：`inline_edit`、`outline_approval`、`quality_revision`。

### 4.2 SSE 实时事件协议（`GET /api/reports/{task_id}/stream`）

```text
[ Celery Worker / Async Chat & InlineEdit ]
       │  publish(task_id, event)
       ▼
[ EventBus (Redis Pub/Sub: report:{task_id}:events) ]
  └── (无 Redis 时自动降级进程内 asyncio.Queue 广播)
       │  subscribe(task_id)
       ▼
[ FastAPI SSE Endpoint: GET /api/reports/{task_id}/stream ]
       │  text/event-stream (15s heartbeat + Last-Event-ID / 快照对齐)
       ▼
[ Frontend EventSource / fetch-stream Client ]
```

**标准化 SSE 事件类型**：

| `event` 名称 | 触发时机 | `data` 载荷核心字段 |
| :--- | :--- | :--- |
| `task.status` | 任务状态变更 | `{task_id, status, paused_after_step?, error_msg?}` |
| `step.started` | DAG 步骤开始 | `{step_id, name, skill_id, model_used, started_at}` |
| `step.completed` | DAG 步骤完成 | `{step_id, artifact_id?, version?, token_usage, completed_at}` |
| `step.failed` | DAG 步骤失败 | `{step_id, error, completed_at}` |
| `tool.event` | 单条工具调用产生即推（并立即写库） | 完整 `ReportToolEvent` 序列化对象 |
| `artifact.delta` | 写作/润色/划词改写 Token 流式吐字 | `{artifact_id?, step_id, section_id?, delta, reset?}` |
| `artifact.updated` | 产物新版本落库 | `{artifact_id, step_id, logical_name, version, source_type}` |
| `hitl.outline_ready` | 大纲就绪等待确认 | `{task_id, artifact_id, outline_markdown}` |
| `chat.delta` | 异步对话回复流式片段 | `{message_id, delta}` |
| `chat.completed` | 异步对话/重跑执行结束 | `{message_id, action_type, status, result_meta}` |
| `quality.scored` | 质检完成输出结构化评分 | `{scores, total_score, verdict, revision_triggered}` |

> **鉴权与重连**：因浏览器原生 `EventSource` 不便带自定义 `Authorization` Header，前端可采用 `@microsoft/fetch-event-source`（或原生 `fetch` ReadableStream 读取器）直接携带 `Bearer <access_token>`，并在重连成功后通过 `GET /api/reports/{task_id}/status` + `/artifacts` + `/tool-events` 做一次状态快照对齐，确保绝不漏事件。

### 4.3 新增与变更 REST API 清单

| 方法 & 路径 | 变更类型 | 职责与关键参数 |
| :--- | :--- | :--- |
| `POST /api/reports/generate` | **扩展** | 新增可选表单字段 `auto_approve` (bool，默认 `false`) 与 `template_file_index` (int，将对应上传附件 ID 写入 `ReportTask.template_file_id`)。 |
| `GET /api/reports/{task_id}/stream` | **新增** | 建立 SSE 实时事件流，校验报告归属权；支持 15s keep-alive 心跳。 |
| `POST /api/reports/{task_id}/approve-outline` | **新增** | 请求体 `{outline_content: string, auto_continue?: bool}`。创建大纲新版本（`source_type="outline_approval"`），将状态由 `awaiting_approval` 置为 `running` 并投递后半程执行任务。 |
| `PUT /api/reports/{task_id}/artifacts/{artifact_id}` | **新增** | 请求体 `{content: string, change_reason?: string}`。用户手动编辑保存，创建新版本（`source_type="user_edit"`）；若为「最终报告」，同步更新 `final_report_md` 并清空旧导出路径（待按需重新导出）。 |
| `POST /api/reports/{task_id}/inline-edit` | **新增** | 请求体 `{artifact_id, selected_text, before_context, after_context, instruction}`。异步/流式仅重写选中片段并回填拼接生成 `source_type="inline_edit"` 新版本，同时写入对话记录。 |
| `POST /api/reports/{task_id}/export` | **新增** | 当手动编辑、划词改写或版本恢复导致 `pdf_path/docx_path` 失效时，按需触发重新生成 PDF/DOCX 文件。 |
| `POST /api/reports/{task_id}/chat` | **重构异步** | 创建 `user` 与 `assistant(pending)` 消息记录后立即返回 `202 Accepted`（含 `message_id`），后台异步执行并通过 SSE 推流与更新历史；兼容现有 `target_step_id` / `target_artifact_id` 参数。 |
| `POST /api/reports/{task_id}/rerun/{step_id}` | **重构异步** | 异步触发从指定步骤起的后半程 DAG 重跑，立即返回 `202 Accepted`，进度通过 SSE 推送。 |
| `GET /api/reports/{task_id}/chat/messages` | **新增** | 按时间升序返回该报告持久化的 `report_chat_messages` 列表。 |
| `GET /api/reports/{task_id}/sources` | **新增** | 返回该报告的 `report_sources` 结构化引用列表（供文内悬停芯片与引用来源面板消费）。 |

### 4.4 演进版轻量 DAG 引擎（`backend/pipeline/`）

```mermaid
flowchart TD
    Start(["提交报告任务"]) --> Intake["需求理解 (requirement_intake)"]
    Intake --> ModeBranch{"判断 mode"}

    ModeBranch -->|"edit 原稿精修"| Polish["定向润色与改写 (de_ai_polish)"]
    ModeBranch -->|"generate / template / reference"| Outline["生成大纲 (outline_plan)"]

    Outline --> HitlCheck{"是否开启大纲确认?"}
    HitlCheck -->|"否 (auto_approve=true)"| ParallelLayer
    HitlCheck -->|"是 (默认)"| Wait["暂停: awaiting_approval"]
    Wait -->|"用户审核/修改并提交 approve-outline"| ParallelLayer

    subgraph ParallelLayer ["并发执行层 (asyncio.gather)"]
        direction LR
        Research["资料收集 (research_collect)<br/>reference模式侧重附件"]
        DataAnalyze["数据分析 (data_analyze)<br/>仅存在附件时触发"]
    end

    ParallelLayer --> Draft["分章节长文撰写 (draft_report)"]
    Draft --> Polish
    Polish --> Quality["结构化质量检查 (quality_check)"]
    Quality --> RevCheck{"NEEDS_REVISION 且 revision_count < 1?"}
    RevCheck -->|"是: 携带改进意见回炉"| Polish
    RevCheck -->|"否: 通过或达上限"| Export["导出 PDF / DOCX (export_files)"]
    Export --> Done(["完成: completed"])
```

**引擎核心升级机制**：
1. **拓扑分层并发**：`PipelineExecutor` 解析步骤 `depends_on` 构建有向无环图，同一拓扑层级内的就绪步骤通过 `asyncio.gather` 并发执行（例如 `research_collect` 与可选前置分析，以及未来扩展的多节并行撰写），各自持有独立 DB Session 或串行提交锁避免 asyncpg 并发冲突。
2. **中断与恢复（`awaiting_approval`）**：`outline_plan` 完成后，若非 `auto_approve` 且未批准过，Executor 将 `task.status` 置为 `awaiting_approval`、`dag_plan.paused_after_step = "outline_plan"` 并推送 `hitl.outline_ready` 事件后优雅退出 Worker；用户调用 `/approve-outline` 后，基于 `_rebuild_context` 从 DB 产物表恢复上下文并继续执行剩余步骤（完全兼容从任意断点续跑）。
3. **实时事件与 Token 推流**：为 `PipelineContext` 注入 `emit_event(evt)` 与 `emit_delta(delta)` 回调——技能每产生一条 `tool_event` 立即写库并向 `EventBus` 广播，不再等整个步骤结束才批量持久化。
4. **孤儿任务启动兜底**：在 FastAPI lifespan 与 Celery `worker_ready` 信号中扫描超过阈值（如 `task_time_limit`）仍处于 `running / planning` 且无活跃协程的任务，自动标记为 `failed` 并记录原因，解决硬杀 Worker 卡死问题。

### 4.5 核心功能（5+1 项）详细设计

1. **真·深度研究与引用溯源（`research_collect` + `report_sources`）**
   - 根据需求与大纲章节生成细分检索 Query（`generate`/`template` 走全网 + 附件；`reference` 模式以附件全文分块摘要为主、网络检索为辅或关闭）。
   - 使用 `httpx`（异步并发 + 超时控制 + User-Agent 保护）+ `BeautifulSoup` 提取 Top 搜索结果网页正文，生成干净摘要存入 `report_sources.fetched_excerpt` 并分配递增 `citation_index`。
   - 将带编号 `[1] [2] ...` 的来源清单注入后续写作与润色 Prompt，约束模型在关键事实与数据处标注 `[N]`，前端即可直接渲染可悬停验证的引用芯片。
2. **质检自动修订闭环与评分卡（`quality_review`）**
   - 要求 `QualityReviewSkill` 输出包含 Markdown 评语 + 严格 JSON 块的 5 维评分（需求匹配度、内容深度、结构质量、数据准确性、表达质量，各 1–10 分）及具体修改指令数组 `revision_instructions`。
   - `PipelineExecutor` 检测到 `NEEDS_REVISION` 且 `revision_count < 1` 时，自动携带 `revision_instructions` 触发一轮定向修订（`de_ai_polish` / `draft_report` 局部改写，生成 `source_type="quality_revision"` 版本）并重新执行一次 `quality_check`；推送 `quality.scored` 事件供前端渲染 5 维雷达图/评分条。
3. **4 种报告模式真正差异化落地（`planner.py` + Adapters）**
   - `generate`：标准全流程（需求 → 大纲 → HITL → 并发调研/数据 → 分章撰写 → 润色 → 质检 → 导出）。
   - `template`：在 `requirement_intake` 读取 `template_file_id` 对应附件提取骨架结构，要求 `outline_plan` 与 `draft_report` 严格对齐模板章节与格式。
   - `reference`：以附件资料为核心证据源，`research_collect` 转为深度精读与交叉索引附件，严格禁止无依据外推。
   - `edit`：自动跳过 `outline_plan` 与 `research_collect`（同时跳过 HITL 门），`requirement_intake` 提取 `template_file_id`（或首份附件）原稿与用户修改诉求，直接驱动 `de_ai_polish` 进行定向精修与结构优化，随后质检与导出。
4. **交互式图表与沙箱图表自动嵌入（`data_analyze` + Canvas + `ExportService`）**
   - 修复 `CodeExecutor` Docker 启动参数：将任务的附件目录以只读模式 `-v <task_upload_dir>:/inputs:ro` 挂载进容器，并将 Prompt 中的路径指向 `/inputs/<filename>`，使 Pandas/Openpyxl 真正能读取到上传的 CSV/XLSX。
   - 容器执行结束后，将工作目录中生成的 `.png/.svg` 图表统一复制至 `images/reports/{task_id}/`，并在 `data_analyze` 产物及最终报告对应分析章节自动插入标准 Markdown 图片引用（`![图表标题](/static/reports/{task_id}/chart_1.png)`），同时兼容 `ExportService` 导出 PDF/DOCX 时正确解析本地图片路径。
   - 支持模型输出 ```` ```recharts ```` 结构化 JSON 图表规格（经前端安全校验后用项目已有 `recharts` 渲染为可交互悬浮图表）及 ```` ```mermaid ```` 架构/流程图。
5. **分章节长文撰写引擎（`report_draft`）**
   - 解析 `report_outline` 中的 H2（`##`）章节列表；按章节依次（或分组并行）调用 LLM 撰写，输入包含：当前章节大纲要点、前置章节紧凑摘要（保证上下文连贯与不重复）、对应章节的 `[N]` 引用来源及数据分析图表；每完成一节即通过 `artifact.delta` 推送至 Canvas，最终拼接统一交由 `de_ai_polish` 做全局语气与衔接润色。
6. **通用 OpenAI-compatible `LLMClient` 与 Token 成本透明**
   - 将 `services/llm_client.py` 中的 `DeepSeekClient` 抽象为通用 `LLMClient`（保留别名兼容旧引用），支持通过环境变量或模型路由配置不同 Provider（DeepSeek / OpenAI / Gemini / OpenRouter 等 OpenAI 兼容协议端点）及异步流式接口 `chat_stream()`。
   - 前端接口汇总 `agent_nodes[].token_usage`（数据库已有字段），在 Canvas 左栏状态区及「步骤详情」Popover 中展示各步骤与总计 Token 消耗。

---

## 5. 分期实施路线图（4 个可独立验收的 Milestone）

| 阶段 | 核心交付范围 | 可独立验收标准 |
| :--- | :--- | :--- |
| **Milestone 1**<br>后端实时底座 + DAG 引擎与 HITL 基础设施 | • `EventBus`（Redis Pub/Sub + 内存降级）与 `GET /stream` SSE 端点<br>• `tool_events` 实时落库 + `LLMClient` 流式接口抽象<br>• `PipelineExecutor` 拓扑并发 + `awaiting_approval` 断点与 `POST /approve-outline`<br>• `report_chat_messages` 表 + `/chat` & `/rerun` 异步化<br>• `PUT /artifacts/{id}` 手动保存与 `POST /inline-edit` 划词改写<br>• Worker 启动孤儿任务兜底扫描 | 1. 新增后端单测覆盖 DAG 分层并发、HITL 暂停与恢复、`EventBus` 降级广播全部通过；<br>2. 通过请求测试可直接观测 SSE 实时推送步骤与工具事件；<br>3. `/chat` 异步返回 `202` 且刷新页面后历史记录完整保留；<br>4. 现有核心接口保持向后兼容。 |
| **Milestone 2**<br>前端工作台与 Canvas 双栏重做（Claude/Linear 风格） | • 纸感浅色 / 炭黑深色双主题 Token + `@tailwindcss/typography` + `remark-gfm` + 代码高亮 + `diff`<br>• 可折叠侧边栏（含「新建报告」与「最近报告」直达）<br>• 居中 Prompt 创建页（4 模式胶囊 + HITL/全自动开关 + 指定模板附件 + 示例卡片）<br>• 详情页可拖拽 Canvas 双栏（左栏状态/Token 统计/折叠时间线/大纲暂停提示/持久化 SSE 对话；右栏全宽阅读/手动编辑/版本 Diff/浮动 TOC/大纲结构化审核编辑器/划词局部改写浮窗） | 1. `cd frontend && npm run build && npm run lint` 全绿（TS 严格模式零报错）；<br>2. 桌面端双栏拖拽与窄屏 Tab 切换正常；<br>3. 端到端走通「创建报告 → 大纲暂停审核调整 → 确认继续 → 实时流式预览 → 划词局部改写 → 版本 Diff 对比与恢复 → 导出」。 |
| **Milestone 3**<br>深研质量跃迁（真抓取溯源 + 分章长文 + 质检闭环 + 4 模式落地） | • `report_sources` 表与 `GET /sources` + 网页正文并发抓取<br>• 前端正文 `[1][2]` 悬停引用芯片与「引用来源」证据面板<br>• 分章节长文撰写引擎（按节流式推送 Canvas）<br>• 结构化 5 维质检 + 自动回炉修订 1 轮 + 前端 Recharts 质检评分卡<br>• `generate / template / reference / edit` 4 种模式差异化 DAG 全面打通 | 1. 4 种模式分别发起任务并验证走各自预期 DAG 路径；<br>2. 报告正文中的 `[N]` 引用芯片可悬停查看真实网页摘录并跳转原链；<br>3. 构造低分场景可观测到自动修订 1 轮并渲染 5 维雷达图/评分条。 |
| **Milestone 4**<br>可视化增强 + 生产打磨与契约同步 | • 修复 `data_analyze` Docker 沙箱附件只读挂载与 PNG 图表复制、正文自动嵌图及 PDF/DOCX 导出嵌图<br>• Canvas 渲染交互式 Recharts JSON 图表块与 Mermaid 图表<br>• 补齐附件下载端点与删除报告同步清理磁盘文件（收尾 `docs/api-contract.md` 遗留高优债务）<br>• 按项目规范全量同步更新 `docs/api-contract.md` 与 `AGENTS.md` | 1. 上传真实 CSV/XLSX 在沙箱生成图表并同时在 Canvas、PDF、DOCX 正确展示；<br>2. 报告正文含 Mermaid 与交互图表可正常渲染与交互；<br>3. 全套 `pytest` + `npm run build` + `npm run lint` 全绿，契约文档与 `AGENTS.md` 零偏差。 |

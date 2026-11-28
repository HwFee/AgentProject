# Agent 工作指南

## 项目结构

前后端分离的 AI 报告生成系统：

- `backend/` — Python FastAPI + SQLAlchemy (async) + Celery
  - 入口：`main.py`（lifespan 启动建表、注册 `event_bus` 主循环并清理超时孤儿任务与中断对话消息）
  - 数据库：PostgreSQL (asyncpg)，Celery 与实时事件总线用 Redis（不可达时自动降级进程内队列）
  - 模型：`models/`（含 `ReportChatMessage`、`ReportSource` 与 `TaskStatus.AWAITING_APPROVAL`），路由：`routers/`（含 `stream.py` SSE 流），CRUD：`crud/`（含 `chat_message.py`、`source.py`），服务：`services/`（含 `event_bus.py`、`llm_client.py` 流式客户端、`export.py` 支持将 Mermaid 流程图/Recharts 图表/静态图片/Unicode 符号完整渲染嵌入 PDF 与 DOCX）
  - 报告流水线：`pipeline/`（4 模式 `planner` + 拓扑分层并发 `executor` + HITL 大纲确认门 + 质检 1 轮自动修订闭环），技能适配器：`skills/adapters/`（`_build_skill_pool` 中 8 个内置 Python 适配器优先级高于 `../skills/*/SKILL.md` 外置包，禁止覆盖内置核心步骤）
  - 工具层：`tools/`（`web_search.py` & `web_fetcher.py` 统一使用 DeepSeek `/tools/search` & `/tools/fetch`；`code_executor.py` Docker 沙箱）
  - 静态文件挂载在 `/static`，对应 `images/` 目录；附件上传目录 `uploads/reports/{task_id}/` 支持受控下载与删任务同步清理
  - 已删除死代码（2026-08-07）：`legacy/`、`agents/`、`services/skill_registry.py`、`services/tool_registry.py`、`tools/db_query.py`、`tools/file_parser.py`、`schemas/admin.py`、`utils/token_tracker.py`（勿恢复）
- `frontend/` — React 19 + Vite + TypeScript + Tailwind CSS
  - 入口：`src/main.tsx`，路由：`src/App.tsx`（admin 页面与报告详情页 React.lazy 分包）
  - 页面：`src/pages/`（`NewReport.tsx` 居中 Prompt 指挥框、`ReportDetail.tsx` 可拖拽 Canvas 双栏工作台、`pages/admin/` 管理后台）；旧 `src/app/**/page.tsx` 结构已废弃
  - 状态与实时流：Zustand（authStore/uiStore 含侧栏折叠态）、TanStack Query（`src/api/`，统计查询统一归入 `['reports', 'stats']` 并随增删停实时联动失效）、原生 `fetch` SSE Hook（`src/hooks/useReportStream.ts`，使用 `requestAnimationFrame` 合并高频流式 delta）
  - Canvas 组件：`src/components/report/`（`ReportDetail` 采用 GPU `translate3d` 引导线 + Pointer Capture 零重排分栏拖拽；`CanvasReader` 含 `React.memo` 隔离的 Markdown AST 层、受画布工具栏开关控制的可完全卸载 TOC 抽屉、引用悬停芯片与划词局部改写；`MermaidBlock` 按需动态加载 `mermaid`；另有 `CanvasEditor`、`OutlineApprovalEditor`、`VersionDiffView`、`QualityScorecardView`、`SourcesPanel`、`CanvasChartBlock`）
  - 全局文案单点真相：`src/lib/constants.ts`（状态/模式/流水线步骤标签），toast：`src/lib/toast.ts`
  - 设计规范与样式：`DESIGN.md`（5 模块规范：去框中框/冗余副标题、90:10 中性色 `#181818` / `#6A6A6A` + 单一强调色、Geist 字体、4px 栅格、按意图展示次要操作）；通过 `@fontsource-variable/geist` 加载 Geist 字体，根字号响应式缩放（16px / ≥1280px 17px / ≥1800px 18px），`reicon-react` + `src/components/ui/IconFrame.tsx` 统一 `1.5rem × 1.5rem` 透明框内 `1.125rem` / `1.5px` 描边图标；CSS 变量 token 化（`src/index.css`，支持 `darkMode: 'class'`），下拉选择统一使用 `src/components/ui/select.tsx`（禁止原生 `<select>`），启用 `@tailwindcss/typography`、`remark-gfm`、`rehype-highlight`、`diff`、`mermaid`；禁止散写具体色值
  - 路径别名：`@/` 映射到 `src/`
- `skills/` — Agent 技能库（docx/pdf/pptx/xlsx 等文档处理）
- 代码执行沙箱：`tools/code_executor.py` 默认 Docker 沙箱执行 LLM 生成的代码（`code_exec_backend=docker`，镜像 `report-agent-code-runner:latest`，Dockerfile 在 `backend/docker/`），支持只读挂载任务附件目录到 `/inputs:ro` 并将生成图表收集至 `images/reports/{task_id}/` 自动嵌入正文与 PDF/DOCX；daemon 不可用或 `disabled` 时 `data_analyze` 自动跳过代码执行、降级文本分析（不回落宿主执行）；`host` 后端仅限本地调试（RCE 风险）
- `DESIGN.md` — 前端 5 模块界面设计规范与工程落地约定
- `docs/api-contract.md` — 后端 API 契约（含 2026-11-28 SSE 与 Canvas 增量）；`docs/frontend-refactor-plan.md` — 2026-08-07 前端大重构计划与依据；`docs/upgrade-blueprint.md` — 2026-11-28 全栈 Canvas 工作台与架构升级蓝图

## CodeGraph

项目已安装 CodeGraph v0.9.6，索引位于 `.codegraph/codegraph.db`。
**查看代码结构、符号关系、调用链时，优先使用 CodeGraph 而不是手动 grep。**
初始化/同步：`codegraph init -i`（在项目根目录）

## 开发命令

### 一键启动（Windows / Linux）
```powershell
# Windows PowerShell 一键启动前后端（自动探测 Redis，无 Redis 时使用 inline 模式）
.\start.ps1
# 启动并自动打开浏览器
.\start.ps1 -Open
# 强制同时启动 Celery Worker
.\start.ps1 -WithWorker
# 仅停止服务（释放 5173 / 8000 端口）
.\start.ps1 -Stop
# CMD / 双击启动
start.bat
```
```bash
# Linux / macOS
./start.sh
```

### 后端
```bash
cd backend
# 安装依赖
pip install -r requirements.txt
# 启动服务
uvicorn main:app --reload --port 8000
# 启动 Celery worker
celery -A config.celery worker --loglevel=info
```

### 前端
```bash
cd frontend
# 安装依赖（含 @fontsource-variable/geist、reicon-react、@tailwindcss/typography、remark-gfm、rehype-highlight、highlight.js、diff、mermaid）
npm install
# 开发服务器
npm run dev        # 默认端口 5173
# 构建
npm run build
# 检查
npm run lint
```

## 搜索与外部能力规范

1. **LLM 与网络搜索/抓取提供方**：
   - LLM Chat/Stream 支持 **DeepSeek**（默认）与 **TokenRhythm**（`LLM_PROVIDER=tokenrhythm`，Base URL `https://tokenrhythm.studio/v1`，通过 `settings.active_llm_*` 自动路由）；
   - 项目内业务网络搜索与抓取使用 DeepSeek Provider（`backend/tools/web_search.py` 调用 `/tools/search`，`backend/tools/web_fetcher.py` 调用 `/tools/fetch`）。
2. **Agent 检索规范**：涉及具体时间时先用 Python `datetime.now()` 查看当前时间；遇到具体技术文档/库问题时调用 Context7 MCP 获取最新文档

## 数据库

- 使用 SQLAlchemy 2.0 async ORM
- 数据库 URL 从环境变量读取（`DATABASE_URL`）
- PostgreSQL Web 服务用连接池引擎，`max_overflow=20, pool_size=10`；Celery Worker 用 `NullPool`
- 本地开发支持 `sqlite+aiosqlite:///./data/dev.db`（`config/database.py` 自动建父目录并跳过连接池参数）
- 启动时自动建表：`Base.metadata.create_all`

## 注意事项

- 后端 CORS 已配置允许 `localhost:5173`
- 前端 TypeScript 严格模式开启，`noUnusedLocals` 和 `noUnusedParameters` 为 true
- `.log` 文件已加入 `.gitignore`，不要追踪日志
- `skills/` 下部分目录是独立 git 仓库（如 `academic-deep-research`, `csv-data-summarizer` 等）
- `.agents/skills/` 是 Agent 开发技能（superpowers 套件 + 前端优化类技能），junction 到中央仓库 `C:/Users/17445/Desktop/HwFee-skills`，已加入 `.gitignore`，不要追踪、不要删除
- 标题占位自动替换：NewReport 空标题时置 auto_title；requirement_intake/大纲/成稿提取正式标题经 pipeline/title_sync.py 写回 ReportTask.title（H1 或 intake JSON title），启动时 lifespan 回填修复历史占位标题
- 划词局部改写为 202 异步流式：routers/artifact.py inline-edit 立即持久化 user+pending assistant 消息并返回 202（Celery run_inline_edit_task 或 asyncio fallback），chat_orchestrator.inline_edit_async 流式改写选区并经 chat.delta/chat.completed SSE 推送；前端 useInlineEdit/useChatEdit 走 onMutate 乐观插入消息对（临时负 id），失败回滚
- 任务取消是**步骤内协作式快速中断**：`stop` 写库 `cancelled` + 清扫 running 节点为 cancelled 并广播；执行器在 `execute()` 惰性注入 `pipeline/cancel_probe.py` 节流探针（~0.4s，run_coroutine_threadsafe 回主循环查库，命中锁存），Skill 工作线程在 LLM 流式/搜索/章节循环中经 `context.check_cancelled()` 与 `cancel_check` 抛出 `TaskCancelledError`；`DeepSeekClient.chat_stream(_sync)` 支持可选 `cancel_check` 参数（命中即关闭流）；执行器捕获后节点置 `cancelled`（非 failed）、不写残缺产物；Celery 任务外层显式 `except TaskCancelledError: return False` 不重试
- run_seq 防脏写：`dag_plan.run_seq` 在 generate/approve-outline/resume/rerun 时递增，探针与 `_finalize_and_export` 校验快照不一致即放弃写入，杜绝「停止后立刻继续」新旧执行流并发脏写
- 取消竞态防护：`ReportCRUD.update_task_status_guarded`（条件 UPDATE WHERE status!=cancelled + expire_all，调用后必须重新加载任务实体）用于 planning/running/failed 推进；`rerun_from_step` 执行后检查 `executor._cancelled` 跳过导出与 completed 广播
- 断点续跑：`POST /api/reports/{task_id}/resume`（cancelled/failed 可用）经 `_rebuild_resume_context` 从 ReportArtifact/AgentNode/ReportSource 重建上下文（含 sources/chart_markdown），只执行未完成步骤；`paused_after_step==outline_plan` 时恢复回 awaiting_approval；**在大纲确认门之前取消的 HITL 任务恢复时执行器仍带 `pause_after_step=outline_plan`，跑到大纲后停在 awaiting_approval 不跳门**；恢复/完成后 `error_msg` 清空防残留红横幅；前端 `useResumeReport` + 详情页「继续生成」按钮（cancelled/failed 显示）+ 列表行内「继续」操作
- 步骤重跑（rerun）：`POST /api/reports/{task_id}/rerun/{step_id}` 允许 completed/failed/cancelled，提交时递增 run_seq 并**同时将任务置 running、清空 error_msg、广播 task.status**（否则后台 `update_task_status_guarded` 必拦截致重跑必败）；入队后启动前再被取消仍被守卫精准拦下
- 节点清扫共用：`ReportCRUD.cancel_running_nodes(db, task_id)` 批量将 running 节点置 cancelled 并写 completed_at，用户侧 `/stop` 与管理员 `/api/admin/tasks/{id}/stop` 共用；`update_node_status` 对 completed/failed/cancelled 均写 completed_at
- 并发层取消收敛：执行器拓扑层 `asyncio.gather(return_exceptions=True)` 等整层兄弟步骤收束后再统一检查（取消优先、其次重抛异常）；`_run_step` 在 skill 返回后落库前二次取消检查防旧执行流覆盖写新 run_seq——**主事件循环内必须 `await CancelProbe.check_async()` 真实查库**（同步 `check_cancelled()` 被探针防死锁逻辑短路为 no-op），非 CancelProbe 自定义回调保持同步检查兼容；全部 8 个内置 skill 中 6 个 LLM 调用点在 `cancel_check` 非 None 时走 `chat_stream_sync` 流式中断（`data_analyze` 因单测 mock 签名保留 chat_sync + 前后检查点；`research_collect` 网页抓取用 as_completed + cancel_futures 中止）
- FastAPI lifespan 与 Celery `worker_ready` 会扫描超时孤儿任务兜底置 `failed`

- PDF 导出排版规范（services/export.py）：表格列宽按各列内容字符数加权分配（最小 12% 兜底）、表头灰底加粗、单元格绘制采用 dry_run 测量+统一行高二遍渲染；正文引用标记 `[n]` 前置空格剥离使其粘连前词防止换行散落

## 截图留存规范

E2E 验证入口：`python e2e_matrix.py`（场景矩阵：happy path 深断言 / HITL 审纲门 / cancelled 重跑 / failed 恢复 / 慢步骤取消，证据输出 `e2e_screenshots/matrix/` + `summary.json`，全部断言必须通过才算验证完成）。

`e2e_screenshots/` 只保留**当前系统状态**的截图：bug 在 E2E 验证中被发现并修复后，必须删除修复前/中间迭代状态的旧截图，仅保留修复后最终状态的截图，防止过期画面误导后续判断

## 变更同步规范

**任何代码修改、新增功能、配置变更或新约定，都必须同步更新 `AGENTS.md`。**

- 添加新依赖 → 更新开发命令或项目结构章节
- 修改目录结构 → 更新项目结构章节
- 新增代码规范或约束 → 追加到对应章节或新建章节
- 变更数据库配置 → 更新数据库章节
- **原则：`AGENTS.md` 必须始终准确反映项目的当前状态**，不能与实际代码脱节

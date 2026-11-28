import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { GitCompare, Loader2 } from 'lucide-react'
import ArrowLeft from 'reicon-react/icons/ArrowLeft'
import Award from 'reicon-react/icons/Award'
import Copy3 from 'reicon-react/icons/Copy3'
import Coins from 'reicon-react/icons/Coins'
import DocumentDownload from 'reicon-react/icons/DocumentDownload'
import DocumentText from 'reicon-react/icons/DocumentText'
import Edit2 from 'reicon-react/icons/Edit2'
import Eye from 'reicon-react/icons/Eye'
import FileText from 'reicon-react/icons/FileText'
import Globe from 'reicon-react/icons/Globe'
import Maximize2 from 'reicon-react/icons/Maximize2'
import MinimizeSquare3 from 'reicon-react/icons/MinimizeSquare3'
import Paperclip from 'reicon-react/icons/Paperclip'
import Refresh from 'reicon-react/icons/Refresh'
import StopCircle3 from 'reicon-react/icons/StopCircle3'
import Play3 from 'reicon-react/icons/Play3'
import TextalignLeft from 'reicon-react/icons/TextalignLeft'
import {
  isActiveStatus,
  isExecutingStatus,
  useArtifactVersions,
  useChatMessages,
  useReport,
  useReportArtifacts,
  useReportPipeline,
  useReportSources,
  useReportStatus,
  useToolEvents,
} from '@/api/queries'
import {
  useApproveOutline,
  useChatEdit,
  useExportReport,
  useInlineEdit,
  useRerunStep,
  useResumeReport,
  useRestoreVersion,
  useSaveArtifact,
  useStopReport,
} from '@/api/mutations'
import { apiClient } from '@/api/client'
import { useReportStream } from '@/hooks/useReportStream'
import { Skeleton } from '@/components/ui/skeleton'
import { StatusBadge } from '@/components/ui/StatusBadge'
import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/select'
import { IconFrame } from '@/components/ui/IconFrame'
import { ConfirmDialog } from '@/components/ui/dialog'
import { toast } from '@/lib/toast'
import { modeLabel } from '@/lib/constants'
import { cn, staticUrl } from '@/lib/utils'
import { buildStepRows, extractToc, parseScorecardFromMarkdown } from '@/components/report/model'
import { StepTimeline } from '@/components/report/StepTimeline'
import { ChatComposer } from '@/components/report/ChatComposer'
import { CanvasReader } from '@/components/report/CanvasReader'
import { CanvasEditor } from '@/components/report/CanvasEditor'
import { OutlineApprovalEditor } from '@/components/report/OutlineApprovalEditor'
import { VersionDiffView } from '@/components/report/VersionDiffView'
import { QualityScorecardView } from '@/components/report/QualityScorecardView'
import { SourcesPanel } from '@/components/report/SourcesPanel'
import type { Artifact, QualityScorecard, ToolEvent } from '@/types'

type CanvasView = 'read' | 'edit' | 'diff' | 'quality' | 'sources'

export default function ReportDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const reportId = Number(id)

  const [streamConnected, setStreamConnected] = useState(false)
  const { data: report, isLoading } = useReport(reportId, streamConnected)
  const { data: statusData } = useReportStatus(reportId, streamConnected)
  const { data: pipeline } = useReportPipeline(reportId, streamConnected)

  const active = isActiveStatus(report?.status) || isActiveStatus(statusData?.status)
  const executing = isExecutingStatus(report?.status) || isExecutingStatus(statusData?.status)

  const { data: chatMessagesData } = useChatMessages(reportId)
  const chatMessages = useMemo(() => (Array.isArray(chatMessagesData) ? chatMessagesData : []), [chatMessagesData])
  const hasPendingChat = chatMessages.some((m) => m.status === 'pending' || m.status === 'streaming')

  const stream = useReportStream(reportId, active || hasPendingChat, setStreamConnected)

  const { data: artifactData } = useReportArtifacts(reportId, executing, streamConnected)
  const { data: toolEventData } = useToolEvents(reportId, undefined, executing, streamConnected)
  const { data: sourcesData } = useReportSources(reportId)

  const artifacts = useMemo(() => (Array.isArray(artifactData) ? artifactData : []), [artifactData])
  const toolEvents = useMemo(() => (Array.isArray(toolEventData) ? toolEventData : []), [toolEventData])
  const sources = useMemo(() => (Array.isArray(sourcesData) ? sourcesData : []), [sourcesData])
  const nodes = useMemo(() => statusData?.nodes || [], [statusData])
  const attachments = statusData?.attachments || []

  const [selectedArtifactId, setSelectedArtifactId] = useState<number | null>(null)
  const [canvasView, setCanvasView] = useState<CanvasView>('read')
  const [mobileTab, setMobileTab] = useState<'process' | 'canvas'>('canvas')
  const [canvasFullscreen, setCanvasFullscreen] = useState(false)
  const [showToc, setShowToc] = useState(true)
  const [showTokensPopover, setShowTokensPopover] = useState(false)
  const [rerunningStep, setRerunningStep] = useState<string | null>(null)
  const [confirmRerun, setConfirmRerun] = useState<string | null>(null)

  // 零重排、零 React 重渲染的 GPU 分栏拖拽引用
  const splitContainerRef = useRef<HTMLDivElement>(null)
  const dragGuideRef = useRef<HTMLDivElement>(null)
  const dragShieldRef = useRef<HTMLDivElement>(null)
  const leftWidthPctRef = useRef(34)
  const dragBoundsRef = useRef<{ left: number; width: number; pendingPct: number } | null>(null)
  const dragRafRef = useRef<number | null>(null)

  const chatMutation = useChatEdit()
  const rerunMutation = useRerunStep()
  const restoreMutation = useRestoreVersion()
  const approveOutlineMutation = useApproveOutline()
  const saveArtifactMutation = useSaveArtifact()
  const inlineEditMutation = useInlineEdit()
  const exportMutation = useExportReport()
  const stopMutation = useStopReport()
  const resumeMutation = useResumeReport()

  const artifactsById = useMemo(() => new Map(artifacts.map((art) => [art.id, art])), [artifacts])
  const artifactOptions = useMemo(
    () =>
      artifacts.map((art) => ({
        value: String(art.id),
        label: `${art.logical_name} (v${art.current_version?.version || 1})`,
      })),
    [artifacts]
  )
  const outlineArtifact = useMemo(
    () => artifacts.find((art) => art.step_id === 'outline_plan') || null,
    [artifacts]
  )
  const qualityArtifact = useMemo(
    () => artifacts.find((art) => art.step_id === 'quality_check') || null,
    [artifacts]
  )
  const finalArtifact = useMemo(
    () => artifacts.find((art) => art.logical_name === '最终报告') || artifacts[artifacts.length - 1] || null,
    [artifacts]
  )

  const selectedArtifact = useMemo(() => {
    if (selectedArtifactId && artifactsById.has(selectedArtifactId)) {
      return artifactsById.get(selectedArtifactId) || null
    }
    if (report?.status === 'awaiting_approval' && outlineArtifact) {
      return outlineArtifact
    }
    return finalArtifact
  }, [artifactsById, finalArtifact, outlineArtifact, report?.status, selectedArtifactId])

  const { data: versions } = useArtifactVersions(reportId, selectedArtifact?.id)

  const stepRows = useMemo(
    () =>
      buildStepRows({
        nodes,
        pipelineSteps: pipeline?.steps,
        artifacts,
        toolEvents,
      }),
    [nodes, pipeline, artifacts, toolEvents]
  )

  const tokenSummary = useMemo(() => {
    let total = 0
    const perStep: Array<{ name: string; total: number; model?: string }> = []
    for (const s of stepRows) {
      const t = Number(s.tokenUsage?.total_tokens || 0)
      if (t > 0) {
        total += t
        perStep.push({ name: s.name, total: t, model: s.modelUsed })
      }
    }
    return { total, perStep }
  }, [stepRows])

  const qualityScorecard = useMemo<QualityScorecard | null>(() => {
    const reviewEvt = [...toolEvents].reverse().find((e) => e.event_type === 'review')
    const evtScores = reviewEvt?.output_data?.scores as QualityScorecard['scores'] | undefined
    if (evtScores && Object.keys(evtScores).length > 0) {
      return {
        scores: evtScores,
        total_score: (reviewEvt?.output_data?.total_score as number | undefined) ?? null,
        verdict: reviewEvt?.output_data?.passed === false ? 'NEEDS_REVISION' : 'PASS',
        strengths: (reviewEvt?.output_data?.strengths as string[] | undefined) || [],
        improvements: (reviewEvt?.output_data?.improvements as string[] | undefined) || [],
      }
    }
    return parseScorecardFromMarkdown(qualityArtifact?.current_version?.content)
  }, [qualityArtifact?.current_version?.content, toolEvents])

  const canEdit = report?.status === 'completed' || report?.status === 'failed'
  const canResume = report?.status === 'cancelled' || report?.status === 'failed'
  const canRerunSteps = canEdit || report?.status === 'cancelled'
  const isAwaitingApproval = report?.status === 'awaiting_approval'

  const finishSplitDrag = useCallback((commit: boolean) => {
    if (dragRafRef.current !== null) {
      cancelAnimationFrame(dragRafRef.current)
      dragRafRef.current = null
    }
    const bounds = dragBoundsRef.current
    dragBoundsRef.current = null
    document.body.style.cursor = ''
    document.body.style.userSelect = ''
    if (dragGuideRef.current) {
      dragGuideRef.current.style.opacity = '0'
    }
    if (dragShieldRef.current) {
      dragShieldRef.current.style.display = 'none'
    }
    if (commit && bounds && splitContainerRef.current) {
      leftWidthPctRef.current = bounds.pendingPct
      splitContainerRef.current.style.setProperty('--left-pane-width', `${bounds.pendingPct.toFixed(2)}%`)
    }
  }, [])

  useEffect(() => {
    return () => finishSplitDrag(false)
  }, [finishSplitDrag])

  const handleSplitterPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!splitContainerRef.current) return
    e.preventDefault()
    e.currentTarget.setPointerCapture(e.pointerId)
    const rect = splitContainerRef.current.getBoundingClientRect()
    const initialPct = leftWidthPctRef.current
    const initialX = (initialPct / 100) * rect.width
    dragBoundsRef.current = { left: rect.left, width: rect.width, pendingPct: initialPct }
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
    if (dragShieldRef.current) {
      dragShieldRef.current.style.display = 'block'
    }
    if (dragGuideRef.current) {
      dragGuideRef.current.style.transform = `translate3d(${initialX}px, 0, 0)`
      dragGuideRef.current.style.opacity = '1'
    }
  }

  const handleSplitterPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const bounds = dragBoundsRef.current
    if (!bounds || bounds.width <= 0) return
    const pct = Math.max(24, Math.min(54, ((e.clientX - bounds.left) / bounds.width) * 100))
    bounds.pendingPct = pct
    const x = (pct / 100) * bounds.width
    if (dragRafRef.current === null) {
      dragRafRef.current = requestAnimationFrame(() => {
        dragRafRef.current = null
        if (dragGuideRef.current && dragBoundsRef.current) {
          dragGuideRef.current.style.transform = `translate3d(${x}px, 0, 0)`
        }
      })
    }
  }

  const handleSelectArtifact = useCallback(
    (event: ToolEvent, artifact?: Artifact) => {
      const target = artifact || (event.artifact_id ? artifactsById.get(event.artifact_id) : undefined)
      if (target) {
        setSelectedArtifactId(target.id)
        setCanvasView('read')
        setMobileTab('canvas')
      }
    },
    [artifactsById]
  )

  const handleChatSend = useCallback(
    async (message: string) => {
      const mentionedStep = stepRows.find(
        (step) => message.includes(`@${step.name}`) || message.includes(`@${step.id}`)
      )
      const resp = await chatMutation.mutateAsync({
        taskId: reportId,
        message,
        targetStepId: mentionedStep?.id,
        targetArtifactId: mentionedStep ? undefined : selectedArtifact?.id,
      })
      if (resp.error) {
        toast.error(resp.error)
      } else {
        toast.success('指令已提交，正在实时处理')
      }
      return resp
    },
    [chatMutation, reportId, selectedArtifact?.id, stepRows]
  )

  const handleRerunRequest = useCallback((stepId: string) => {
    setConfirmRerun(stepId)
  }, [])

  const handleCloseToc = useCallback(() => {
    setShowToc(false)
  }, [])

  const handleOpenSources = useCallback(() => {
    setCanvasView('sources')
  }, [])

  const handleInlineEdit = useCallback(
    async ({
      selectedText,
      beforeContext,
      afterContext,
      instruction,
    }: {
      selectedText: string
      beforeContext: string
      afterContext: string
      instruction: string
    }) => {
      if (!selectedArtifact) return
      try {
        const resp = await inlineEditMutation.mutateAsync({
          taskId: reportId,
          artifactId: selectedArtifact.id,
          selectedText,
          beforeContext,
          afterContext,
          instruction,
        })
        if (resp.error) {
          toast.error(resp.error)
        } else {
          toast.success('修改指令已发送，正在局部改写')
        }
      } catch {
        toast.error('局部改写指令提交失败')
      }
    },
    [inlineEditMutation, reportId, selectedArtifact]
  )

  const handleRerun = async () => {
    if (!confirmRerun) return
    const stepId = confirmRerun
    setConfirmRerun(null)
    setRerunningStep(stepId)
    try {
      const resp = await rerunMutation.mutateAsync({ taskId: reportId, stepId })
      if (resp.error) toast.error(resp.error)
      else toast.success('已触发步骤重跑')
    } catch {
      toast.error('重跑触发失败')
    } finally {
      setRerunningStep(null)
    }
  }

  const handleDownloadAttachment = async (attId: number, filename: string) => {
    try {
      const resp = await apiClient.get(`/api/reports/${reportId}/attachments/${attId}/download`, {
        responseType: 'blob',
      })
      const url = URL.createObjectURL(resp.data as Blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      a.click()
      URL.revokeObjectURL(url)
    } catch {
      toast.error('附件下载失败')
    }
  }

  const baseMarkdown = selectedArtifact?.current_version?.content || report?.final_report_md || ''
  const isLiveStreamingIntoCanvas =
    Boolean(stream.streamingArtifactText) &&
    (!selectedArtifact ||
      selectedArtifact.step_id === stream.streamingStepId ||
      selectedArtifact.logical_name === '最终报告')
  const displayMarkdown = isLiveStreamingIntoCanvas
    ? stream.streamingArtifactText
    : baseMarkdown

  const deferredMarkdown = useDeferredValue(displayMarkdown)
  const hasToc = useMemo(() => extractToc(deferredMarkdown).length >= 2, [deferredMarkdown])

  const pdfHref = staticUrl(report?.pdf_path)
  const docxHref = staticUrl(report?.docx_path)
  const needsReexport =
    report?.status === 'completed' && !report?.pdf_path && !report?.docx_path && Boolean(baseMarkdown)

  const handleCopyMarkdown = async () => {
    if (!displayMarkdown) return
    try {
      await navigator.clipboard.writeText(displayMarkdown)
      toast.success('已复制 Markdown 到剪贴板')
    } catch {
      toast.error('复制失败')
    }
  }

  if (isLoading) {
    return (
      <div className="flex h-full flex-col gap-4">
        <Skeleton className="h-10 w-72" />
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-[34%_1fr]">
          <Skeleton className="h-full" />
          <Skeleton className="h-full" />
        </div>
      </div>
    )
  }

  if (!report) {
    return (
      <div className="flex h-full flex-col items-center justify-center text-muted-foreground">
        <p className="text-base">报告不存在或已被删除</p>
        <button onClick={() => navigate('/reports')} className="mt-3 text-sm text-primary hover:underline">
          返回报告列表
        </button>
      </div>
    )
  }

  const showOutlineApproval =
    isAwaitingApproval &&
    canvasView === 'read' &&
    (!selectedArtifact || selectedArtifact.step_id === 'outline_plan')

  return (
    <div className="-m-8 flex h-screen flex-col overflow-hidden bg-background">
      {/* 顶部工作台 Header */}
      <header className="flex h-16 shrink-0 items-center justify-between gap-3 border-b border-border bg-card px-5">
        <div className="flex min-w-0 items-center gap-3">
          <button
            type="button"
            onClick={() => navigate('/reports')}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border bg-card text-foreground transition-colors hover:bg-accent"
            aria-label="返回"
            title="返回报告列表"
          >
            <IconFrame icon={ArrowLeft} />
          </button>
          <h1 className="truncate text-lg font-semibold text-foreground" title={report.title}>
            {report.title}
          </h1>
          <StatusBadge status={report.status} />
          <span className="hidden h-6 items-center justify-center rounded-full bg-muted px-3 text-xs font-medium leading-none text-muted-foreground sm:inline-flex">
            {modeLabel(report.mode)}
          </span>
          {(active || hasPendingChat) && (
            <span
              className="hidden items-center gap-2 text-xs text-muted-foreground md:inline-flex"
              title={streamConnected ? 'SSE 实时连接中' : '轮询同步中'}
            >
              <span
                className={cn(
                  'h-2 w-2 rounded-full',
                  streamConnected ? 'bg-success animate-pulse' : 'bg-warning'
                )}
              />
              {streamConnected ? '实时流' : '同步中'}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {tokenSummary.total > 0 && (
            <div className="relative">
              <button
                type="button"
                onClick={() => setShowTokensPopover((v) => !v)}
                className="inline-flex h-9 items-center gap-2 rounded-lg border border-border bg-card px-3 text-sm leading-none text-muted-foreground transition-colors hover:text-foreground"
              >
                <IconFrame icon={Coins} iconClassName="text-warning" />
                <span>{tokenSummary.total.toLocaleString()} tok</span>
              </button>
              {showTokensPopover && (
                <div className="absolute right-0 top-full z-40 mt-2 w-64 rounded-xl border border-border bg-popover p-4 text-sm">
                  <div className="mb-2 font-semibold text-foreground">步骤 Token 消耗</div>
                  <div className="space-y-2 text-xs">
                    {tokenSummary.perStep.map((item) => (
                      <div key={item.name} className="flex items-center justify-between gap-2">
                        <span className="truncate text-muted-foreground">{item.name}</span>
                        <span className="font-mono text-foreground">{item.total.toLocaleString()}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {!active && canResume && (
            <Button
              variant="outline"
              size="sm"
              disabled={resumeMutation.isPending}
              onClick={() =>
                resumeMutation.mutate(reportId, {
                  onSuccess: (resp) =>
                    toast.success(
                      resp?.status === 'awaiting_approval' ? '已恢复至大纲确认，请审阅后继续' : '断点续跑已启动'
                    ),
                  onError: () => toast.error('断点续跑启动失败'),
                })
              }
              className="gap-1 text-success hover:text-success"
            >
              <IconFrame icon={Play3} />
              <span>继续生成</span>
            </Button>
          )}

          {active && (
            <Button
              variant="outline"
              size="sm"
              disabled={stopMutation.isPending}
              onClick={() =>
                stopMutation.mutate(reportId, {
                  onSuccess: () => toast.success('已发送停止信号'),
                  onError: () => toast.error('停止失败'),
                })
              }
              className="gap-1 text-warning hover:text-warning"
            >
              <IconFrame icon={StopCircle3} />
              <span>停止</span>
            </Button>
          )}

          {/* 移动端 Tab 切换 */}
          <div className="flex h-9 items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 text-sm lg:hidden">
            <button
              type="button"
              onClick={() => setMobileTab('process')}
              className={cn(
                'inline-flex h-full items-center justify-center rounded-lg px-3 leading-none',
                mobileTab === 'process' ? 'bg-card font-medium text-foreground' : 'text-muted-foreground'
              )}
            >
              过程与对话
            </button>
            <button
              type="button"
              onClick={() => setMobileTab('canvas')}
              className={cn(
                'inline-flex h-full items-center justify-center rounded-lg px-3 leading-none',
                mobileTab === 'canvas' ? 'bg-card font-medium text-foreground' : 'text-muted-foreground'
              )}
            >
              报告画布
            </button>
          </div>
        </div>
      </header>

      {/* 主体：可拖拽双栏 Canvas 工作台 */}
      <div
        ref={splitContainerRef}
        className="relative flex min-h-0 flex-1 overflow-hidden"
      >
        {/* GPU 合成层拖拽引导线与事件遮罩：拖拽期间零文档重排 */}
        <div
          ref={dragShieldRef}
          style={{ display: 'none' }}
          className="fixed inset-0 z-30 cursor-col-resize"
        />
        <div
          ref={dragGuideRef}
          style={{ opacity: 0 }}
          className="pointer-events-none absolute inset-y-0 left-0 z-40 w-0.5 bg-primary will-change-transform"
        />

        {!canvasFullscreen && (
          <section
            className={cn(
              'canvas-left-pane min-h-0 flex-col overflow-hidden border-r border-border bg-card',
              mobileTab === 'process' ? 'flex w-full lg:flex' : 'hidden lg:flex',
              'lg:shrink-0'
            )}
          >
            <div className="flex h-full min-h-0 w-full flex-col">
              {isAwaitingApproval && (
                <div className="border-b border-warning/30 bg-warning/10 px-4 py-3 text-sm text-foreground">
                  <span className="font-semibold text-warning">等待大纲确认：</span>
                  请在右侧画布审阅调整章节后，点击「确认大纲并继续生成」。
                </div>
              )}

              {report.error_msg && (
                <div className="border-b border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
                  {report.error_msg}
                </div>
              )}

              {attachments.length > 0 && (
                <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-3">
                  <IconFrame icon={Paperclip} iconClassName="text-muted-foreground" />
                  {attachments.map((att) => (
                    <button
                      key={att.id}
                      type="button"
                      onClick={() => void handleDownloadAttachment(att.id, att.filename)}
                      className="inline-flex h-8 items-center gap-1 rounded-lg border border-border bg-card px-3 text-xs text-foreground transition-colors hover:border-primary/40 hover:text-primary"
                      title="点击下载附件"
                    >
                      <IconFrame icon={FileText} iconClassName="text-success" />
                      <span className="max-w-[140px] truncate leading-none">{att.filename}</span>
                    </button>
                  ))}
                </div>
              )}

              <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto px-4 py-4">
                <div className="mb-3 flex items-center justify-between">
                  <span className="text-sm font-semibold text-foreground">执行流水线</span>
                  <span className="text-xs text-muted-foreground">
                    {stepRows.filter((s) => s.status === 'completed').length}/{stepRows.length} 步骤
                  </span>
                </div>
                <StepTimeline
                  steps={stepRows}
                  artifactsById={artifactsById}
                  canRerun={canRerunSteps}
                  rerunningStep={rerunningStep}
                  onRerun={handleRerunRequest}
                  onSelectArtifact={handleSelectArtifact}
                />
              </div>

              <ChatComposer
                messages={chatMessages}
                streamingChat={stream.streamingChat}
                disabled={!canEdit}
                disabledHint={active ? '报告生成完成后可发送修改指令' : undefined}
                pending={chatMutation.isPending || hasPendingChat}
                onSend={handleChatSend}
              />
            </div>
          </section>
        )}

        {!canvasFullscreen && (
          <div
            role="separator"
            aria-orientation="vertical"
            aria-label="调整左右栏宽度"
            onPointerDown={handleSplitterPointerDown}
            onPointerMove={handleSplitterPointerMove}
            onPointerUp={() => finishSplitDrag(true)}
            onPointerCancel={() => finishSplitDrag(false)}
            className="group relative z-20 -mx-1 hidden w-3 shrink-0 cursor-col-resize select-none items-center justify-center lg:flex"
          >
            <span className="h-full w-0.5 bg-transparent transition-colors group-hover:bg-primary/45" />
          </div>
        )}

        {/* 右栏：Canvas 主文档画布 */}
        <section
          className={cn(
            'min-h-0 min-w-0 flex-1 flex-col bg-card',
            mobileTab === 'canvas' ? 'flex' : 'hidden lg:flex'
          )}
        >
          {/* 画布工具栏 */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-3">
            <div className="flex flex-wrap items-center gap-2">
              {artifactOptions.length > 0 && (
                <Select
                  size="sm"
                  value={String(selectedArtifact?.id || '')}
                  onChange={(val) => {
                    setSelectedArtifactId(Number(val))
                    setCanvasView('read')
                  }}
                  options={artifactOptions}
                  className="min-w-[160px]"
                />
              )}

              <div className="flex h-9 items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 text-sm">
                <button
                  type="button"
                  onClick={() => setCanvasView('read')}
                  className={cn(
                    'inline-flex h-full items-center justify-center gap-1 rounded-lg px-3 leading-none transition-colors',
                    canvasView === 'read' ? 'bg-card font-medium text-foreground' : 'text-muted-foreground hover:text-foreground'
                  )}
                >
                  <IconFrame icon={Eye} />
                  <span>阅读</span>
                </button>
                <button
                  type="button"
                  disabled={!selectedArtifact || executing}
                  onClick={() => setCanvasView('edit')}
                  className={cn(
                    'inline-flex h-full items-center justify-center gap-1 rounded-lg px-3 leading-none transition-colors disabled:opacity-40',
                    canvasView === 'edit' ? 'bg-card font-medium text-foreground' : 'text-muted-foreground hover:text-foreground'
                  )}
                >
                  <IconFrame icon={Edit2} />
                  <span>编辑</span>
                </button>
                <button
                  type="button"
                  disabled={!versions || versions.length < 1}
                  onClick={() => setCanvasView('diff')}
                  className={cn(
                    'inline-flex h-full items-center justify-center gap-1 rounded-lg px-3 leading-none transition-colors disabled:opacity-40',
                    canvasView === 'diff' ? 'bg-card font-medium text-foreground' : 'text-muted-foreground hover:text-foreground'
                  )}
                >
                  <IconFrame icon={GitCompare} />
                  <span>Diff</span>
                </button>
                {qualityScorecard && (
                  <button
                    type="button"
                    onClick={() => setCanvasView('quality')}
                    className={cn(
                      'inline-flex h-full items-center justify-center gap-1 rounded-lg px-3 leading-none transition-colors',
                      canvasView === 'quality'
                        ? 'bg-card font-medium text-foreground'
                        : 'text-muted-foreground hover:text-foreground'
                    )}
                  >
                    <IconFrame icon={Award} />
                    <span>质检评分</span>
                  </button>
                )}
                {sources.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setCanvasView('sources')}
                    className={cn(
                      'inline-flex h-full items-center justify-center gap-1 rounded-lg px-3 leading-none transition-colors',
                      canvasView === 'sources'
                        ? 'bg-card font-medium text-foreground'
                        : 'text-muted-foreground hover:text-foreground'
                    )}
                  >
                    <IconFrame icon={Globe} />
                    <span>来源 ({sources.length})</span>
                  </button>
                )}
              </div>
            </div>

            <div className="flex items-center gap-2">
              {canvasView === 'read' && !showOutlineApproval && hasToc && (
                <button
                  type="button"
                  onClick={() => setShowToc((v) => !v)}
                  className={cn(
                    'hidden h-9 items-center gap-1 rounded-lg border border-border px-3 text-sm font-medium leading-none transition-colors xl:inline-flex',
                    showToc
                      ? 'bg-accent text-foreground'
                      : 'bg-card text-muted-foreground hover:bg-accent hover:text-foreground'
                  )}
                  title={showToc ? '收起目录导航' : '展开目录导航'}
                >
                  <IconFrame icon={TextalignLeft} />
                  <span>目录</span>
                </button>
              )}

              <Button
                variant="ghost"
                size="sm"
                disabled={!displayMarkdown}
                onClick={handleCopyMarkdown}
                className="gap-1 px-3"
                title="复制 Markdown"
              >
                <IconFrame icon={Copy3} />
                <span className="hidden sm:inline">复制</span>
              </Button>

              {needsReexport ? (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={exportMutation.isPending}
                  onClick={() =>
                    exportMutation.mutate(reportId, {
                      onSuccess: () => toast.success('PDF / DOCX 已重新生成'),
                      onError: () => toast.error('重新导出失败'),
                    })
                  }
                  className="gap-1"
                >
                  <IconFrame
                    icon={exportMutation.isPending ? Loader2 : Refresh}
                    iconClassName={exportMutation.isPending ? 'animate-spin' : undefined}
                  />
                  <span>重新导出</span>
                </Button>
              ) : (
                <>
                  {pdfHref && (
                    <a
                      href={pdfHref}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex h-9 items-center gap-1 rounded-lg border border-border px-3 text-sm font-medium leading-none text-foreground transition-colors hover:bg-accent"
                    >
                      <IconFrame icon={DocumentDownload} />
                      <span>PDF</span>
                    </a>
                  )}
                  {docxHref && (
                    <a
                      href={docxHref}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex h-9 items-center gap-1 rounded-lg border border-border px-3 text-sm font-medium leading-none text-foreground transition-colors hover:bg-accent"
                    >
                      <IconFrame icon={DocumentDownload} />
                      <span>DOCX</span>
                    </a>
                  )}
                </>
              )}

              <button
                type="button"
                onClick={() => setCanvasFullscreen((v) => !v)}
                className="hidden h-9 w-9 items-center justify-center rounded-lg border border-border text-muted-foreground transition-colors hover:bg-accent hover:text-foreground lg:inline-flex"
                title={canvasFullscreen ? '退出全屏画布' : '展开全屏画布'}
                aria-label={canvasFullscreen ? '退出全屏画布' : '展开全屏画布'}
              >
                <IconFrame icon={canvasFullscreen ? MinimizeSquare3 : Maximize2} />
              </button>
            </div>
          </div>

          {/* 画布内容区 */}
          <div className="min-h-0 flex-1 overflow-hidden">
            {showOutlineApproval ? (
              <OutlineApprovalEditor
                key={`${outlineArtifact?.id}-${outlineArtifact?.current_version_id}`}
                initialMarkdown={outlineArtifact?.current_version?.content || ''}
                submitting={approveOutlineMutation.isPending}
                onApprove={(outlineContent) => {
                  approveOutlineMutation.mutate(
                    { taskId: reportId, outlineContent },
                    {
                      onSuccess: () => {
                        setSelectedArtifactId(null)
                        toast.success('大纲已确认，继续深度研究与撰写')
                      },
                      onError: () => toast.error('确认大纲失败'),
                    }
                  )
                }}
              />
            ) : canvasView === 'edit' && selectedArtifact ? (
              <CanvasEditor
                key={`${selectedArtifact.id}-${selectedArtifact.current_version_id}`}
                initialContent={selectedArtifact.current_version?.content || ''}
                saving={saveArtifactMutation.isPending}
                onSave={async (content, changeReason) => {
                  try {
                    await saveArtifactMutation.mutateAsync({
                      taskId: reportId,
                      artifactId: selectedArtifact.id,
                      content,
                      changeReason,
                    })
                    toast.success('已保存为新版本')
                    setCanvasView('read')
                  } catch {
                    toast.error('保存失败')
                  }
                }}
              />
            ) : canvasView === 'diff' ? (
              <VersionDiffView
                versions={versions || []}
                currentVersionId={selectedArtifact?.current_version_id}
                restoring={restoreMutation.isPending}
                onRestoreVersion={(versionId) => {
                  if (!selectedArtifact) return
                  restoreMutation.mutate(
                    { taskId: reportId, artifactId: selectedArtifact.id, versionId },
                    {
                      onSuccess: () => {
                        toast.success('已恢复到所选版本')
                        setCanvasView('read')
                      },
                      onError: () => toast.error('版本恢复失败'),
                    }
                  )
                }}
              />
            ) : canvasView === 'quality' ? (
              <QualityScorecardView
                scorecard={qualityScorecard}
                rawMarkdown={qualityArtifact?.current_version?.content}
              />
            ) : canvasView === 'sources' ? (
              <SourcesPanel sources={sources} />
            ) : displayMarkdown ? (
              <CanvasReader
                markdown={displayMarkdown}
                sources={sources}
                showToc={showToc}
                onCloseToc={handleCloseToc}
                isStreaming={isLiveStreamingIntoCanvas}
                canInlineEdit={Boolean(selectedArtifact) && (canEdit || isAwaitingApproval)}
                inlineEditPending={inlineEditMutation.isPending}
                onInlineEdit={handleInlineEdit}
                onOpenSources={handleOpenSources}
              />
            ) : executing ? (
              <div className="flex h-full flex-col items-center justify-center p-8 text-center text-muted-foreground">
                <Loader2 className="mb-4 h-8 w-8 animate-spin text-primary" />
                <div className="text-base font-semibold text-foreground">AI 多 Agent 正在协同研究中</div>
                <div className="mt-2 text-sm">
                  大纲与正文生成后将实时流式呈现于此画布
                </div>
              </div>
            ) : (
              <div className="flex h-full flex-col items-center justify-center p-8 text-center text-muted-foreground">
                <IconFrame icon={DocumentText} className="mb-3 opacity-40" />
                <div className="text-sm">暂无可预览内容</div>
              </div>
            )}
          </div>
        </section>
      </div>

      <ConfirmDialog
        open={!!confirmRerun}
        onClose={() => setConfirmRerun(null)}
        onConfirm={handleRerun}
        title="重跑步骤"
        description="将重跑该步骤及其全部下游步骤，相关产物会生成新版本。确定重跑？"
        confirmText="重跑"
      />
    </div>
  )
}

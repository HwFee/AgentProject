import { useRef, useState } from 'react'
import type { ComponentType } from 'react'
import { useNavigate } from 'react-router-dom'
import Sparkles from 'reicon-react/icons/Sparkles'
import Layout from 'reicon-react/icons/Layout'
import BookOpen from 'reicon-react/icons/BookOpen'
import Edit2 from 'reicon-react/icons/Edit2'
import Paperclip from 'reicon-react/icons/Paperclip'
import X from 'reicon-react/icons/X'
import FileText from 'reicon-react/icons/FileText'
import ArrowUp from 'reicon-react/icons/ArrowUp'
import TickCircle from 'reicon-react/icons/TickCircle'
import Star from 'reicon-react/icons/Star'
import Text3 from 'reicon-react/icons/Text3'
import { useCreateReport } from '@/api/mutations'
import { IconFrame, type UniformIconProps } from '@/components/ui/IconFrame'
import { toast } from '@/lib/toast'
import { MODE_LABELS, REPORT_MODES } from '@/lib/constants'
import { cn, formatBytes } from '@/lib/utils'
import type { ReportMode } from '@/types'

const modeIcons: Record<ReportMode, ComponentType<UniformIconProps>> = {
  generate: Sparkles,
  template: Layout,
  reference: BookOpen,
  edit: Edit2,
}

const INSPIRATION_PROMPTS: Array<{
  title: string
  mode: ReportMode
  prompt: string
}> = [
  {
    title: 'AI Agent 技术演进研报',
    mode: 'generate',
    prompt:
      '撰写一份《2026 企业级 AI Agent 架构演进与工程落地白皮书》，涵盖多智能体编排、RAG 与工具调用安全沙箱、可观测性与 ROI 评估指标，要求结构严谨并附关键数据来源。',
  },
  {
    title: '上传资料深度研究',
    mode: 'reference',
    prompt:
      '基于我上传的业务数据与参考文档，提炼核心增长瓶颈、分区域对比指标与可执行改善建议，所有结论须标注来源依据。',
  },
  {
    title: '按模板结构填充周报/季报',
    mode: 'template',
    prompt:
      '严格按照上传模板文件的章节与排版要求，结合最新进展生成 Q4 技术研发复盘与下一阶段规划报告。',
  },
  {
    title: '原稿去 AI 化精修润色',
    mode: 'edit',
    prompt:
      '对上传原稿进行专业编辑精修：消除 AI 套话与重复过渡词，强化核心论点的判断力，优化小标题层级并补充可落地的行动清单。',
  },
]

const MAX_FILES = 10
const ACCEPT = '.pdf,.docx,.txt,.md,.xlsx,.csv'

export default function NewReportPage() {
  const [title, setTitle] = useState('')
  const [showTitleInput, setShowTitleInput] = useState(false)
  const [requirement, setRequirement] = useState('')
  const [mode, setMode] = useState<ReportMode>('generate')
  const [autoApprove, setAutoApprove] = useState(false)
  const [files, setFiles] = useState<File[]>([])
  const [templateFileIndex, setTemplateFileIndex] = useState<number | null>(null)
  const [isDragging, setIsDragging] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const createReport = useCreateReport()
  const navigate = useNavigate()

  const addFiles = (newFiles: FileList | null) => {
    const incoming = Array.from(newFiles || [])
    if (incoming.length === 0) return
    if (files.length + incoming.length > MAX_FILES) {
      toast.error(`最多上传 ${MAX_FILES} 个文件`)
      return
    }
    setFiles((prev) => {
      const next = [...prev, ...incoming]
      if ((mode === 'template' || mode === 'edit') && templateFileIndex === null && next.length > 0) {
        setTemplateFileIndex(0)
      }
      return next
    })
  }

  const removeFile = (idx: number) => {
    setFiles((prev) => prev.filter((_, i) => i !== idx))
    if (templateFileIndex === idx) {
      setTemplateFileIndex(null)
    } else if (templateFileIndex !== null && idx < templateFileIndex) {
      setTemplateFileIndex(templateFileIndex - 1)
    }
  }

  const deriveTitle = (req: string) => {
    const firstLine = req.trim().split(/\r?\n/)[0] || '未命名技术报告'
    return firstLine.length > 36 ? `${firstLine.slice(0, 36)}...` : firstLine
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!requirement.trim()) {
      toast.error('请先输入您的报告需求')
      return
    }
    const isAutoTitle = !title.trim()
    const finalTitle = title.trim() || deriveTitle(requirement)
    try {
      const result = await createReport.mutateAsync({
        title: finalTitle,
        requirement: requirement.trim(),
        mode,
        autoApprove: mode === 'edit' ? true : autoApprove,
        autoTitle: isAutoTitle,
        templateFileIndex: mode === 'template' || mode === 'edit' ? templateFileIndex : null,
        files,
      })
      toast.success('任务已创建，正在进入 Canvas 工作台')
      navigate(`/reports/${result.task_id}`)
    } catch {
      toast.error('创建失败，请检查输入后重试')
    }
  }

  const needsTemplateMarker = mode === 'template' || mode === 'edit'

  return (
    <div className="mx-auto flex min-h-[calc(100vh-4rem)] w-full max-w-5xl flex-col justify-center py-10">
      <div className="mb-8 text-center">
        <h1 className="text-3xl font-semibold tracking-tight text-foreground">
          今天想研究或撰写什么报告？
        </h1>
      </div>

      {/* 居中 Prompt 指挥框 */}
      <form
        onSubmit={handleSubmit}
        onDragOver={(e) => {
          e.preventDefault()
          setIsDragging(true)
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={(e) => {
          e.preventDefault()
          setIsDragging(false)
          addFiles(e.dataTransfer.files)
        }}
        className={cn(
          'rounded-2xl border bg-card transition-colors',
          isDragging ? 'border-primary ring-2 ring-primary/20' : 'border-border'
        )}
      >
        {showTitleInput && (
          <div className="flex items-center gap-3 border-b border-border px-6 py-4">
            <span className="shrink-0 text-sm font-medium text-muted-foreground">报告标题</span>
            <input
              type="text"
              placeholder="留空则自动从需求提炼标题"
              className="flex-1 bg-transparent text-base font-medium text-foreground outline-none placeholder:text-muted-foreground/60"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              maxLength={200}
            />
          </div>
        )}

        <div className="px-6 pt-6">
          <textarea
            placeholder="描述您想要的报告主题、核心问题、目标受众、篇幅与数据要求..."
            className="min-h-[160px] w-full resize-none bg-transparent text-base leading-relaxed text-foreground outline-none placeholder:text-muted-foreground"
            value={requirement}
            onChange={(e) => setRequirement(e.target.value)}
            maxLength={5000}
          />
        </div>

        {files.length > 0 && (
          <div className="flex flex-wrap gap-2 px-6 pb-4">
            {files.map((file, i) => {
              const isPrimary = needsTemplateMarker && templateFileIndex === i
              return (
                <div
                  key={`${file.name}-${i}`}
                  className={cn(
                    'flex h-9 items-center gap-2 rounded-lg border px-3 text-sm',
                    isPrimary
                      ? 'border-primary/50 bg-primary/5 text-foreground'
                      : 'border-border bg-muted/40 text-foreground'
                  )}
                >
                  <IconFrame icon={FileText} iconClassName="text-muted-foreground" />
                  <span className="max-w-[180px] truncate">{file.name}</span>
                  <span className="text-xs text-muted-foreground">({formatBytes(file.size)})</span>
                  {needsTemplateMarker && (
                    <button
                      type="button"
                      onClick={() => setTemplateFileIndex(i)}
                      className={cn(
                        'inline-flex h-6 items-center gap-1 rounded-lg px-2 text-xs font-medium transition-colors',
                        isPrimary
                          ? 'bg-primary text-primary-foreground'
                          : 'bg-background text-muted-foreground hover:text-foreground'
                      )}
                      title={mode === 'template' ? '设为主模板' : '设为待改原稿'}
                    >
                      <IconFrame icon={Star} />
                      <span>{mode === 'template' ? '主模板' : '待改原稿'}</span>
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => removeFile(i)}
                    className="flex h-6 w-6 items-center justify-center rounded-lg text-muted-foreground hover:text-destructive"
                    aria-label="移除文件"
                  >
                    <IconFrame icon={X} />
                  </button>
                </div>
              )
            })}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 rounded-b-2xl border-t border-border bg-muted/20 px-6 py-4">
          <div className="flex flex-wrap items-center gap-2">
            {REPORT_MODES.map((m) => {
              const Icon = modeIcons[m]
              const active = mode === m
              return (
                <button
                  type="button"
                  key={m}
                  onClick={() => setMode(m)}
                  className={cn(
                    'inline-flex h-9 items-center gap-1 rounded-full px-3 text-sm font-medium leading-none transition-colors',
                    active
                      ? 'bg-primary text-primary-foreground'
                      : 'border border-border bg-card text-muted-foreground hover:text-foreground'
                  )}
                >
                  <IconFrame icon={Icon} />
                  <span>{MODE_LABELS[m]}</span>
                </button>
              )
            })}

            <div className="mx-1 hidden h-5 w-px bg-border sm:block" />

            <button
              type="button"
              disabled={mode === 'edit'}
              onClick={() => setAutoApprove((v) => !v)}
              title={
                mode === 'edit'
                  ? '原稿精修模式自动跳过大纲确认'
                  : '切换大纲确认（HITL）或全自动直出'
              }
              className={cn(
                'inline-flex h-9 items-center gap-1 rounded-full border px-3 text-sm font-medium leading-none transition-colors',
                mode === 'edit'
                  ? 'cursor-not-allowed border-border bg-muted/50 text-muted-foreground/60'
                  : !autoApprove
                    ? 'border-warning/40 bg-warning/10 text-warning'
                    : 'border-border bg-card text-muted-foreground hover:text-foreground'
              )}
            >
              <IconFrame icon={TickCircle} />
              <span>{mode === 'edit' ? '直出精修' : autoApprove ? '全自动直出' : '大纲确认开启'}</span>
            </button>
          </div>

          <div className="ml-auto flex items-center gap-2">
            <button
              type="button"
              onClick={() => setShowTitleInput((v) => !v)}
              className={cn(
                'inline-flex h-9 items-center gap-1 rounded-lg border border-border bg-card px-3 text-sm leading-none text-muted-foreground transition-colors hover:text-foreground',
                showTitleInput && 'border-primary/40 text-foreground'
              )}
              title="自定义报告标题"
            >
              <IconFrame icon={Text3} />
              <span>标题</span>
            </button>

            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept={ACCEPT}
              className="hidden"
              onChange={(e) => {
                addFiles(e.target.files)
                e.target.value = ''
              }}
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              className="inline-flex h-9 items-center gap-1 rounded-lg border border-border bg-card px-3 text-sm leading-none text-muted-foreground transition-colors hover:text-foreground"
              title="上传 PDF / DOCX / XLSX / CSV / TXT / MD"
            >
              <IconFrame icon={Paperclip} />
              <span>附件 {files.length > 0 ? `(${files.length})` : ''}</span>
            </button>

            <button
              type="submit"
              disabled={createReport.isPending || !requirement.trim()}
              className="inline-flex h-9 items-center gap-1 rounded-lg bg-primary px-4 text-sm font-medium leading-none text-primary-foreground transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <span>{createReport.isPending ? '创建中...' : '开始生成'}</span>
              <IconFrame icon={ArrowUp} />
            </button>
          </div>
        </div>
      </form>

      {/* 示例 Prompt 灵感卡片 */}
      <div className="mt-8 grid gap-4 sm:grid-cols-2">
        {INSPIRATION_PROMPTS.map((item) => (
          <button
            key={item.title}
            type="button"
            onClick={() => {
              setMode(item.mode)
              setRequirement(item.prompt)
            }}
            className="group rounded-xl border border-border bg-card p-6 text-left transition-colors hover:border-primary/40"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-base font-semibold text-foreground group-hover:text-primary">
                {item.title}
              </span>
              <span className="inline-flex h-6 items-center rounded-full bg-muted px-3 text-xs font-medium leading-none text-muted-foreground">
                {MODE_LABELS[item.mode]}
              </span>
            </div>
            <p className="mt-2 line-clamp-2 text-sm leading-relaxed text-muted-foreground">
              {item.prompt}
            </p>
          </button>
        ))}
      </div>
    </div>
  )
}

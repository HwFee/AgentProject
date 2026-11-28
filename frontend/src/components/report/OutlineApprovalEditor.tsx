import { useState } from 'react'
import { Loader2 } from 'lucide-react'
import ArrowDown from 'reicon-react/icons/ArrowDown'
import ArrowUp from 'reicon-react/icons/ArrowUp'
import TickCircle from 'reicon-react/icons/TickCircle'
import Code from 'reicon-react/icons/Code'
import List3 from 'reicon-react/icons/List3'
import Add from 'reicon-react/icons/Add'
import Trash3 from 'reicon-react/icons/Trash3'
import { Button } from '@/components/ui/button'
import { IconFrame } from '@/components/ui/IconFrame'

interface OutlineSection {
  id: string
  title: string
  body: string
}

function parseOutline(md: string): { preamble: string; sections: OutlineSection[] } {
  const lines = md.split(/\r?\n/)
  const preambleLines: string[] = []
  const sections: OutlineSection[] = []
  let current: { title: string; bodyLines: string[] } | null = null

  for (const line of lines) {
    const match = line.match(/^##\s+(.+)$/)
    if (match) {
      if (current) {
        sections.push({
          id: `sec_${sections.length}`,
          title: current.title,
          body: current.bodyLines.join('\n').trim(),
        })
      }
      current = { title: match[1].trim(), bodyLines: [] }
    } else if (current) {
      current.bodyLines.push(line)
    } else {
      preambleLines.push(line)
    }
  }

  if (current) {
    sections.push({
      id: `sec_${sections.length}`,
      title: current.title,
      body: current.bodyLines.join('\n').trim(),
    })
  }

  return {
    preamble: preambleLines.join('\n').trim(),
    sections,
  }
}

function serializeOutline(preamble: string, sections: OutlineSection[]): string {
  const parts: string[] = []
  if (preamble.trim()) parts.push(preamble.trim())
  for (const s of sections) {
    const title = s.title.trim() || '未命名章节'
    parts.push(s.body.trim() ? `## ${title}\n${s.body.trim()}` : `## ${title}`)
  }
  return parts.join('\n\n')
}

interface OutlineApprovalEditorProps {
  initialMarkdown: string
  submitting: boolean
  onApprove: (outlineMarkdown: string) => void
}

/** HITL 大纲审核确认编辑器：支持结构化章节增删调序与 Markdown 源码双模式 */
export function OutlineApprovalEditor({
  initialMarkdown,
  submitting,
  onApprove,
}: OutlineApprovalEditorProps) {
  const initialParsed = parseOutline(initialMarkdown)
  const [mode, setMode] = useState<'structured' | 'raw'>(() =>
    initialParsed.sections.length === 0 ? 'raw' : 'structured'
  )
  const [preamble, setPreamble] = useState(() => initialParsed.preamble)
  const [sections, setSections] = useState<OutlineSection[]>(() => initialParsed.sections)
  const [rawText, setRawText] = useState(initialMarkdown)

  const switchMode = (next: 'structured' | 'raw') => {
    if (next === 'raw' && mode === 'structured') {
      setRawText(serializeOutline(preamble, sections))
    } else if (next === 'structured' && mode === 'raw') {
      const parsed = parseOutline(rawText)
      setPreamble(parsed.preamble)
      setSections(parsed.sections)
    }
    setMode(next)
  }

  const moveSection = (index: number, delta: -1 | 1) => {
    const target = index + delta
    if (target < 0 || target >= sections.length) return
    setSections((prev) => {
      const next = [...prev]
      const [item] = next.splice(index, 1)
      next.splice(target, 0, item)
      return next
    })
  }

  const addSection = () => {
    setSections((prev) => [
      ...prev,
      { id: `sec_new_${Date.now()}`, title: '新增研究章节', body: '- 核心分析要点 1\n- 核心数据支撑' },
    ])
  }

  const handleConfirm = () => {
    const finalMd = mode === 'structured' ? serializeOutline(preamble, sections) : rawText
    onApprove(finalMd)
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-warning/10 px-6 py-3">
        <div className="text-sm font-semibold text-foreground">大纲审核确认</div>
        <div className="flex items-center gap-2">
          <div className="flex h-9 items-center gap-1 rounded-lg border border-border bg-card p-1 text-sm">
            <button
              type="button"
              onClick={() => switchMode('structured')}
              className={`inline-flex h-full items-center justify-center gap-1 rounded-lg px-3 leading-none ${
                mode === 'structured' ? 'bg-accent font-medium text-foreground' : 'text-muted-foreground'
              }`}
            >
              <IconFrame icon={List3} />
              <span>章节视图</span>
            </button>
            <button
              type="button"
              onClick={() => switchMode('raw')}
              className={`inline-flex h-full items-center justify-center gap-1 rounded-lg px-3 leading-none ${
                mode === 'raw' ? 'bg-accent font-medium text-foreground' : 'text-muted-foreground'
              }`}
            >
              <IconFrame icon={Code} />
              <span>Markdown</span>
            </button>
          </div>
          <Button onClick={handleConfirm} disabled={submitting} size="sm" className="gap-1">
            <IconFrame
              icon={submitting ? Loader2 : TickCircle}
              iconClassName={submitting ? 'animate-spin' : undefined}
            />
            <span>确认大纲并继续生成</span>
          </Button>
        </div>
      </div>

      <div className="scrollbar-thin flex-1 overflow-y-auto p-6">
        {mode === 'raw' ? (
          <textarea
            value={rawText}
            onChange={(e) => setRawText(e.target.value)}
            className="h-full min-h-[420px] w-full resize-none rounded-xl border border-input bg-card p-4 font-mono text-sm leading-relaxed text-foreground outline-none focus:border-primary"
          />
        ) : (
          <div className="mx-auto max-w-3xl space-y-4">
            {preamble && (
              <div className="rounded-xl border border-border bg-card p-4">
                <label className="mb-2 block text-xs font-medium text-muted-foreground">
                  标题与摘要方向
                </label>
                <textarea
                  value={preamble}
                  onChange={(e) => setPreamble(e.target.value)}
                  rows={3}
                  className="w-full resize-y rounded-lg border border-input bg-background px-3 py-2 text-sm text-foreground outline-none focus:border-primary"
                />
              </div>
            )}

            {sections.map((sec, idx) => (
              <div
                key={sec.id}
                className="group rounded-xl border border-border bg-card p-4 transition-colors hover:border-primary/30"
              >
                <div className="mb-2 flex items-center gap-2">
                  <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-xs font-semibold text-primary">
                    {idx + 1}
                  </span>
                  <input
                    type="text"
                    value={sec.title}
                    onChange={(e) =>
                      setSections((prev) =>
                        prev.map((item, i) => (i === idx ? { ...item, title: e.target.value } : item))
                      )
                    }
                    className="flex-1 rounded-lg border border-transparent bg-transparent px-2 py-1 text-sm font-semibold text-foreground outline-none focus:border-input focus:bg-background"
                  />
                  <div className="flex items-center gap-1 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
                    <button
                      type="button"
                      onClick={() => moveSection(idx, -1)}
                      disabled={idx === 0}
                      className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-30"
                      title="上移"
                    >
                      <IconFrame icon={ArrowUp} />
                    </button>
                    <button
                      type="button"
                      onClick={() => moveSection(idx, 1)}
                      disabled={idx === sections.length - 1}
                      className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-30"
                      title="下移"
                    >
                      <IconFrame icon={ArrowDown} />
                    </button>
                    <button
                      type="button"
                      onClick={() => setSections((prev) => prev.filter((_, i) => i !== idx))}
                      className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                      title="删除章节"
                    >
                      <IconFrame icon={Trash3} />
                    </button>
                  </div>
                </div>
                <textarea
                  value={sec.body}
                  onChange={(e) =>
                    setSections((prev) =>
                      prev.map((item, i) => (i === idx ? { ...item, body: e.target.value } : item))
                    )
                  }
                  rows={3}
                  placeholder="本节研究重点、数据维度或子标题..."
                  className="w-full resize-y rounded-lg border border-input bg-background px-3 py-2 text-sm leading-relaxed text-foreground outline-none focus:border-primary"
                />
              </div>
            ))}

            <button
              type="button"
              onClick={addSection}
              className="flex h-12 w-full items-center justify-center gap-2 rounded-xl border border-dashed border-border text-xs font-medium text-muted-foreground transition-colors hover:border-primary/50 hover:text-primary"
            >
              <IconFrame icon={Add} />
              <span>添加章节</span>
            </button>
          </div>
        )}
      </div>
    </div>
  )
}

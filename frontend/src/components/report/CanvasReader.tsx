import React, { memo, useMemo, useRef, useState } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeHighlight from 'rehype-highlight'
import { ExternalLink, Loader2 } from 'lucide-react'
import Check from 'reicon-react/icons/Check'
import Copy3 from 'reicon-react/icons/Copy3'
import SidebarRight2 from 'reicon-react/icons/SidebarRight2'
import { IconFrame } from '@/components/ui/IconFrame'
import type { ReportSource } from '@/types'
import { cn, staticUrl } from '@/lib/utils'
import { MermaidBlock } from './MermaidBlock'
import { CanvasChartBlock } from './CanvasChartBlock'
import { InlineEditPopover } from './InlineEditPopover'
import { extractToc, slugifyHeading } from './model'

const REMARK_PLUGINS = [remarkGfm]
const REHYPE_PLUGINS_STATIC = [rehypeHighlight]
const REHYPE_PLUGINS_STREAMING: never[] = []

function CitationChip({
  index,
  source,
  onSelectSource,
}: {
  index: number
  source?: ReportSource
  onSelectSource?: (index: number) => void
}) {
  const [open, setOpen] = useState(false)
  return (
    <span
      className="relative inline-block align-baseline"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <button
        type="button"
        onClick={() => onSelectSource?.(index)}
        className="mx-1 inline-flex h-5 min-w-5 items-center justify-center rounded-lg bg-primary/15 px-1 text-xs font-semibold text-primary transition-colors hover:bg-primary hover:text-primary-foreground"
      >
        {index}
      </button>
      {open && source && (
        <span className="absolute bottom-full left-1/2 z-40 mb-2 w-72 -translate-x-1/2 rounded-xl border border-border bg-popover p-3 text-left text-xs text-popover-foreground">
          <span className="block text-xs font-medium text-primary">
            [{source.citation_index}] {source.domain || '参考来源'}
          </span>
          <a
            href={source.url}
            target="_blank"
            rel="noopener noreferrer"
            className="mt-1 flex items-start gap-1 text-sm font-semibold text-foreground hover:text-primary hover:underline"
          >
            <span className="line-clamp-2">{source.title}</span>
            <ExternalLink className="mt-1 h-3 w-3 shrink-0" />
          </a>
          {(source.fetched_excerpt || source.snippet) && (
            <span className="mt-2 block line-clamp-4 text-xs leading-relaxed text-muted-foreground">
              {source.fetched_excerpt || source.snippet}
            </span>
          )}
        </span>
      )}
    </span>
  )
}

function renderTextWithCitations(
  text: string,
  sourcesMap: Map<number, ReportSource>,
  onSelectSource?: (index: number) => void
): React.ReactNode {
  const regex = /\[(\d{1,2})\]/g
  const parts: React.ReactNode[] = []
  let lastIdx = 0
  let match: RegExpExecArray | null

  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIdx) {
      parts.push(text.slice(lastIdx, match.index))
    }
    const num = Number(match[1])
    const src = sourcesMap.get(num)
    if (src) {
      parts.push(
        <CitationChip
          key={`${match.index}-${num}`}
          index={num}
          source={src}
          onSelectSource={onSelectSource}
        />
      )
    } else {
      parts.push(match[0])
    }
    lastIdx = regex.lastIndex
  }

  if (lastIdx === 0) return text
  if (lastIdx < text.length) parts.push(text.slice(lastIdx))
  return <>{parts}</>
}

function enhanceChildrenCitations(
  children: React.ReactNode,
  sourcesMap: Map<number, ReportSource>,
  onSelectSource?: (index: number) => void
): React.ReactNode {
  if (sourcesMap.size === 0) return children
  return React.Children.map(children, (child) => {
    if (typeof child === 'string') {
      return renderTextWithCitations(child, sourcesMap, onSelectSource)
    }
    return child
  })
}

function CodeBlock({ className, children }: { className?: string; children?: React.ReactNode }) {
  const [copied, setCopied] = useState(false)
  const langMatch = /language-([\w-]+)/.exec(className || '')
  const lang = langMatch?.[1] || ''
  const raw = String(children || '').replace(/\n$/, '')

  if (lang === 'mermaid') {
    return <MermaidBlock code={raw} />
  }
  if (lang === 'recharts') {
    return <CanvasChartBlock raw={raw} />
  }

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(raw)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      // ignore
    }
  }

  return (
    <div className="group relative my-4">
      <button
        type="button"
        onClick={handleCopy}
        className="absolute right-3 top-3 z-10 inline-flex h-8 items-center gap-1 rounded-lg border border-border bg-card/90 px-2 text-xs text-muted-foreground opacity-0 transition-opacity hover:text-foreground group-hover:opacity-100"
      >
        <IconFrame icon={copied ? Check : Copy3} iconClassName={copied ? 'text-success' : undefined} />
        {copied ? '已复制' : '复制'}
      </button>
      <pre className="overflow-x-auto rounded-xl border border-border bg-muted/60 p-4 text-sm leading-relaxed">
        <code className={className}>{children}</code>
      </pre>
    </div>
  )
}

/** 独立缓存 Markdown AST 渲染层：划词浮层或收展目录时不触发重解析 */
const MarkdownArticle = memo(function MarkdownArticle({
  markdown,
  sourcesMap,
  isStreaming,
  onOpenSources,
}: {
  markdown: string
  sourcesMap: Map<number, ReportSource>
  isStreaming: boolean
  onOpenSources?: (citationIndex?: number) => void
}) {
  const components = useMemo<Components>(
    () => ({
      h1: ({ children }) => <h1 id={slugifyHeading(String(children))}>{children}</h1>,
      h2: ({ children }) => <h2 id={slugifyHeading(String(children))}>{children}</h2>,
      h3: ({ children }) => <h3 id={slugifyHeading(String(children))}>{children}</h3>,
      p: ({ children }) => <p>{enhanceChildrenCitations(children, sourcesMap, onOpenSources)}</p>,
      li: ({ children }) => <li>{enhanceChildrenCitations(children, sourcesMap, onOpenSources)}</li>,
      img: ({ src, alt }) => {
        const resolved = src?.startsWith('/static/')
          ? staticUrl(src.slice('/static/'.length))
          : src
        return (
          <figure className="my-6">
            <img
              src={resolved}
              alt={alt || '分析图表'}
              loading="lazy"
              className="mx-auto max-h-[480px] rounded-xl border border-border bg-card p-2"
            />
            {alt && (
              <figcaption className="mt-2 text-center text-sm text-muted-foreground">
                {alt}
              </figcaption>
            )}
          </figure>
        )
      },
      pre: ({ children }) => <>{children}</>,
      code: ({ className, children, ...props }) => {
        const isInline = !className && !String(children).includes('\n')
        if (isInline) {
          return (
            <code className="rounded bg-muted px-2 py-1 text-[0.875em]" {...props}>
              {children}
            </code>
          )
        }
        return <CodeBlock className={className}>{children}</CodeBlock>
      },
    }),
    [sourcesMap, onOpenSources]
  )

  return (
    <article className="canvas-prose mx-auto max-w-4xl">
      <ReactMarkdown
        remarkPlugins={REMARK_PLUGINS}
        rehypePlugins={isStreaming ? REHYPE_PLUGINS_STREAMING : REHYPE_PLUGINS_STATIC}
        components={components}
      >
        {markdown}
      </ReactMarkdown>
    </article>
  )
})

interface CanvasReaderProps {
  markdown: string
  sources: ReportSource[]
  showToc?: boolean
  onCloseToc?: () => void
  isStreaming?: boolean
  canInlineEdit?: boolean
  inlineEditPending?: boolean
  onInlineEdit?: (payload: {
    selectedText: string
    beforeContext: string
    afterContext: string
    instruction: string
  }) => Promise<void>
  onOpenSources?: (citationIndex?: number) => void
}

export const CanvasReader = memo(function CanvasReader({
  markdown,
  sources,
  showToc = true,
  onCloseToc,
  isStreaming = false,
  canInlineEdit = false,
  inlineEditPending = false,
  onInlineEdit,
  onOpenSources,
}: CanvasReaderProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const [selectionState, setSelectionState] = useState<{
    text: string
    before: string
    after: string
    rect: { top: number; left: number }
  } | null>(null)

  const toc = useMemo(() => (showToc ? extractToc(markdown) : []), [markdown, showToc])
  const sourcesMap = useMemo(() => new Map(sources.map((s) => [s.citation_index, s])), [sources])

  const handleMouseUp = () => {
    if (!canInlineEdit || !onInlineEdit || isStreaming) return
    const sel = window.getSelection()
    if (!sel || sel.isCollapsed) {
      return
    }
    const text = sel.toString().trim()
    if (text.length < 4) return
    if (!containerRef.current || !containerRef.current.contains(sel.anchorNode)) return

    const pos = markdown.indexOf(text)
    if (pos === -1) return

    const range = sel.getRangeAt(0)
    const rect = range.getBoundingClientRect()
    setSelectionState({
      text,
      before: markdown.slice(Math.max(0, pos - 300), pos),
      after: markdown.slice(pos + text.length, pos + text.length + 300),
      rect: {
        top: Math.max(12, rect.top - 125),
        left: Math.min(window.innerWidth - 340, Math.max(16, rect.left)),
      },
    })
  }

  const scrollToHeading = (id: string) => {
    const el = containerRef.current?.querySelector(`[id="${CSS.escape(id)}"]`)
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  const handleInlineSubmit = async (instruction: string) => {
    if (!selectionState || !onInlineEdit) return
    const payload = {
      selectedText: selectionState.text,
      beforeContext: selectionState.before,
      afterContext: selectionState.after,
      instruction,
    }
    // 立即收起浮窗并清除选区，使左侧共创对话框即时呈现已发送消息气泡
    setSelectionState(null)
    window.getSelection()?.removeAllRanges()
    await onInlineEdit(payload)
  }

  return (
    <div className="relative flex h-full min-h-0">
      <div
        ref={containerRef}
        onMouseUp={handleMouseUp}
        onMouseDown={() => {
          if (selectionState) setSelectionState(null)
        }}
        className="scrollbar-thin min-h-0 flex-1 overflow-y-auto px-8 py-8 lg:px-12"
      >
        {isStreaming && (
          <div className="mx-auto mb-4 flex max-w-4xl items-center gap-2 rounded-xl border border-primary/30 bg-primary/5 px-4 py-2 text-sm text-primary">
            <IconFrame icon={Loader2} iconClassName="animate-spin" />
            <span>正在实时流式撰写中...</span>
          </div>
        )}

        <MarkdownArticle
          markdown={markdown}
          sourcesMap={sourcesMap}
          isStreaming={isStreaming}
          onOpenSources={onOpenSources}
        />
      </div>

      {/* 右侧大纲目录抽屉：收起后完全卸载，不残留窄条或孤立图标 */}
      {showToc && toc.length >= 2 && (
        <aside
          aria-label="目录导航"
          className="hidden w-64 shrink-0 border-l border-border bg-background/40 xl:flex xl:flex-col"
        >
          <div className="flex shrink-0 items-center justify-between px-4 pb-2 pt-5">
            <span className="text-sm font-medium text-foreground">目录导航</span>
            {onCloseToc && (
              <button
                type="button"
                onClick={onCloseToc}
                className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
                title="收起目录"
                aria-label="收起目录"
              >
                <IconFrame icon={SidebarRight2} />
              </button>
            )}
          </div>
          <nav className="scrollbar-thin flex-1 space-y-1 overflow-y-auto p-3">
            {toc.map((item, i) => (
              <button
                key={`${item.id}-${i}`}
                type="button"
                onClick={() => scrollToHeading(item.id)}
                className={cn(
                  'block w-full truncate rounded-lg px-3 py-2 text-left text-sm text-muted-foreground transition-colors hover:bg-accent hover:text-foreground',
                  item.level === 1 && 'font-semibold text-foreground',
                  item.level === 2 && 'pl-5',
                  item.level === 3 && 'pl-7 text-xs'
                )}
                title={item.text}
              >
                {item.text}
              </button>
            ))}
          </nav>
        </aside>
      )}

      {selectionState && (
        <InlineEditPopover
          rect={selectionState.rect}
          selectedText={selectionState.text}
          pending={inlineEditPending}
          onSubmit={handleInlineSubmit}
          onClose={() => setSelectionState(null)}
        />
      )}
    </div>
  )
})

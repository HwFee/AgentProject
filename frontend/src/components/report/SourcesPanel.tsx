import { ExternalLink } from 'lucide-react'
import Globe from 'reicon-react/icons/Globe'
import { IconFrame } from '@/components/ui/IconFrame'
import type { ReportSource } from '@/types'

export function SourcesPanel({ sources }: { sources: ReportSource[] }) {
  if (!sources || sources.length === 0) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 text-sm text-muted-foreground">
        <IconFrame icon={Globe} />
        <p>暂无抓取的网络引用来源</p>
      </div>
    )
  }

  return (
    <div className="scrollbar-thin h-full overflow-y-auto p-6">
      <div className="mx-auto max-w-3xl divide-y divide-border rounded-xl border border-border bg-card">
        {sources.map((s) => (
          <div
            key={s.id}
            id={`source-card-${s.citation_index}`}
            className="p-6"
          >
            <div className="flex items-start gap-3">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-xs font-semibold text-primary">
                [{s.citation_index}]
              </span>
              <div className="min-w-0 flex-1">
                <a
                  href={s.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-sm font-semibold text-foreground hover:text-primary hover:underline"
                >
                  <span className="break-words">{s.title}</span>
                  <IconFrame icon={ExternalLink} />
                </a>
                <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                  <span>{s.domain || '网页来源'}</span>
                  <span className="truncate">{s.url}</span>
                </div>
                {(s.fetched_excerpt || s.snippet) && (
                  <p className="mt-3 text-xs leading-relaxed text-muted-foreground">
                    {s.fetched_excerpt || s.snippet}
                  </p>
                )}
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

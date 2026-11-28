import TickCircle from 'reicon-react/icons/TickCircle'
import AlertTriangle from 'reicon-react/icons/AlertTriangle'
import {
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Radar,
  RadarChart,
  ResponsiveContainer,
} from 'recharts'
import { IconFrame } from '@/components/ui/IconFrame'
import type { QualityScorecard } from '@/types'
import { parseScorecardFromMarkdown } from './model'

const DIMENSION_LABELS: Array<{ key: keyof QualityScorecard['scores']; label: string }> = [
  { key: 'requirement_match', label: '需求匹配' },
  { key: 'content_depth', label: '内容深度' },
  { key: 'structure_quality', label: '结构质量' },
  { key: 'data_accuracy', label: '数据准确' },
  { key: 'expression_quality', label: '表达质量' },
]

export function QualityScorecardView({
  scorecard,
  rawMarkdown,
}: {
  scorecard: QualityScorecard | null
  rawMarkdown?: string
}) {
  const data = scorecard || parseScorecardFromMarkdown(rawMarkdown)
  if (!data) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
        暂无质量检查评分数据
      </div>
    )
  }

  const chartData = DIMENSION_LABELS.map((d) => ({
    dimension: d.label,
    score: Number(data.scores?.[d.key] ?? 0),
    fullMark: 10,
  }))
  const passed = data.verdict !== 'NEEDS_REVISION'

  return (
    <div className="scrollbar-thin h-full overflow-y-auto p-6">
      <div className="mx-auto max-w-3xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-border bg-card p-6">
          <div className="flex items-center gap-3">
            <IconFrame
              icon={passed ? TickCircle : AlertTriangle}
              iconClassName={passed ? 'text-success' : 'text-warning'}
            />
            <div className="text-[18px] font-semibold text-foreground">
              质量评审结论：{passed ? '通过 (PASS)' : '待修订 (NEEDS_REVISION)'}
            </div>
          </div>
          <div className="text-right">
            <div className="text-3xl font-semibold text-primary">
              {data.total_score ?? '-'}
              <span className="text-sm font-normal text-muted-foreground"> / 50</span>
            </div>
          </div>
        </div>

        <div className="grid gap-6 md:grid-cols-2">
          <div className="h-72 rounded-xl border border-border bg-card p-4">
            <ResponsiveContainer width="100%" height="100%">
              <RadarChart data={chartData}>
                <PolarGrid stroke="hsl(var(--border))" />
                <PolarAngleAxis dataKey="dimension" tick={{ fontSize: 12 }} />
                <PolarRadiusAxis angle={30} domain={[0, 10]} tick={{ fontSize: 10 }} />
                <Radar
                  name="质量评分"
                  dataKey="score"
                  stroke="hsl(var(--primary))"
                  fill="hsl(var(--primary))"
                  fillOpacity={0.28}
                />
              </RadarChart>
            </ResponsiveContainer>
          </div>

          <div className="space-y-3 rounded-xl border border-border bg-card p-6">
            <div className="text-sm font-semibold text-foreground">分项得分</div>
            {DIMENSION_LABELS.map((d) => {
              const val = Number(data.scores?.[d.key] ?? 0)
              return (
                <div key={d.key} className="space-y-1">
                  <div className="flex justify-between text-xs">
                    <span className="text-foreground">{d.label}</span>
                    <span className="font-medium text-muted-foreground">{val} / 10</span>
                  </div>
                  <div className="h-2 overflow-hidden rounded-full bg-muted">
                    <div
                      className="h-full rounded-full bg-primary transition-all"
                      style={{ width: `${Math.min(100, val * 10)}%` }}
                    />
                  </div>
                </div>
              )
            })}
          </div>
        </div>

        {(data.strengths?.length || data.improvements?.length) && (
          <div className="grid gap-4 md:grid-cols-2">
            {data.strengths && data.strengths.length > 0 && (
              <div className="rounded-xl border border-border bg-card p-6">
                <div className="mb-3 text-xs font-semibold text-success">报告优点</div>
                <ul className="space-y-2 text-xs text-foreground">
                  {data.strengths.map((s, i) => (
                    <li key={i}>• {s}</li>
                  ))}
                </ul>
              </div>
            )}
            {data.improvements && data.improvements.length > 0 && (
              <div className="rounded-xl border border-border bg-card p-6">
                <div className="mb-3 text-xs font-semibold text-warning">改进建议</div>
                <ul className="space-y-2 text-xs text-foreground">
                  {data.improvements.map((s, i) => (
                    <li key={i}>• {s}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

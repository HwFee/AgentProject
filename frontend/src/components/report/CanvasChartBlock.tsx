import { memo, useMemo } from 'react'
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

interface ChartSeries {
  key: string
  label?: string
  color?: string
}

interface ChartSpec {
  type: 'bar' | 'line' | 'area' | 'pie'
  title?: string
  xKey: string
  series: ChartSeries[]
  data: Array<Record<string, string | number>>
}

const DEFAULT_PALETTE = [
  'hsl(var(--primary))',
  'hsl(var(--success))',
  'hsl(var(--warning))',
  'hsl(var(--destructive))',
  'hsl(var(--muted-foreground))',
]

function parseChartSpec(raw: string): ChartSpec | null {
  try {
    const obj = JSON.parse(raw) as Partial<ChartSpec>
    if (
      !obj ||
      !obj.type ||
      !['bar', 'line', 'area', 'pie'].includes(obj.type) ||
      !obj.xKey ||
      !Array.isArray(obj.data) ||
      obj.data.length === 0 ||
      !Array.isArray(obj.series) ||
      obj.series.length === 0
    ) {
      return null
    }
    return obj as ChartSpec
  } catch {
    return null
  }
}

/** 渲染 ```recharts JSON 结构化交互图表块 */
export const CanvasChartBlock = memo(function CanvasChartBlock({ raw }: { raw: string }) {
  const spec = useMemo(() => parseChartSpec(raw), [raw])
  if (!spec) {
    return (
      <pre className="overflow-x-auto rounded-lg border border-border bg-muted/60 p-3 text-xs">
        <code>{raw}</code>
      </pre>
    )
  }

  return (
    <div className="my-5 rounded-xl border border-border bg-card p-4 shadow-sm">
      {spec.title && (
        <div className="mb-3 text-sm font-semibold text-foreground">{spec.title}</div>
      )}
      <div className="h-72 w-full">
        <ResponsiveContainer width="100%" height="100%">
          {spec.type === 'bar' ? (
            <BarChart data={spec.data}>
              <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" />
              <XAxis dataKey={spec.xKey} tick={{ fontSize: 12 }} />
              <YAxis tick={{ fontSize: 12 }} />
              <Tooltip />
              <Legend />
              {spec.series.map((s, idx) => (
                <Bar
                  key={s.key}
                  dataKey={s.key}
                  name={s.label || s.key}
                  fill={s.color || DEFAULT_PALETTE[idx % DEFAULT_PALETTE.length]}
                  radius={[4, 4, 0, 0]}
                />
              ))}
            </BarChart>
          ) : spec.type === 'line' ? (
            <LineChart data={spec.data}>
              <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" />
              <XAxis dataKey={spec.xKey} tick={{ fontSize: 12 }} />
              <YAxis tick={{ fontSize: 12 }} />
              <Tooltip />
              <Legend />
              {spec.series.map((s, idx) => (
                <Line
                  key={s.key}
                  type="monotone"
                  dataKey={s.key}
                  name={s.label || s.key}
                  stroke={s.color || DEFAULT_PALETTE[idx % DEFAULT_PALETTE.length]}
                  strokeWidth={2}
                />
              ))}
            </LineChart>
          ) : spec.type === 'area' ? (
            <AreaChart data={spec.data}>
              <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" />
              <XAxis dataKey={spec.xKey} tick={{ fontSize: 12 }} />
              <YAxis tick={{ fontSize: 12 }} />
              <Tooltip />
              <Legend />
              {spec.series.map((s, idx) => {
                const color = s.color || DEFAULT_PALETTE[idx % DEFAULT_PALETTE.length]
                return (
                  <Area
                    key={s.key}
                    type="monotone"
                    dataKey={s.key}
                    name={s.label || s.key}
                    stroke={color}
                    fill={color}
                    fillOpacity={0.2}
                  />
                )
              })}
            </AreaChart>
          ) : (
            <PieChart>
              <Tooltip />
              <Legend />
              <Pie
                data={spec.data}
                dataKey={spec.series[0].key}
                nameKey={spec.xKey}
                cx="50%"
                cy="50%"
                outerRadius={96}
                label
              >
                {spec.data.map((_, idx) => (
                  <Cell key={idx} fill={DEFAULT_PALETTE[idx % DEFAULT_PALETTE.length]} />
                ))}
              </Pie>
            </PieChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  )
})

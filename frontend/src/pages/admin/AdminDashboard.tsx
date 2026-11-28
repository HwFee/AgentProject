import { Link } from 'react-router-dom'
import Users from 'reicon-react/icons/Users'
import FileText from 'reicon-react/icons/FileText'
import Calendar from 'reicon-react/icons/Calendar'
import Clock from 'reicon-react/icons/Clock'
import AlertCircle from 'reicon-react/icons/AlertCircle'
import TrendUp from 'reicon-react/icons/TrendUp'
import TrendDown from 'reicon-react/icons/TrendDown'
import AlertTriangle from 'reicon-react/icons/AlertTriangle'
import ChevronRight from 'reicon-react/icons/ChevronRight'
import Activity from 'reicon-react/icons/Activity'
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from 'recharts'
import { useAdminFailedTasks, useAdminStats, useAdminTokenTrend } from '@/api/queries'
import { Skeleton } from '@/components/ui/skeleton'
import { IconFrame } from '@/components/ui/IconFrame'
import { formatDateTime } from '@/lib/utils'

export default function AdminDashboardPage() {
  const { data: stats, isLoading } = useAdminStats()
  const { data: tokenTrend } = useAdminTokenTrend(7)
  const { data: failedTasks, isLoading: failedLoading } = useAdminFailedTasks(5)

  const mainStats = [
    { label: '总用户数', value: stats?.total_users ?? 0, icon: Users, change: stats?.trends?.total_users ?? 0 },
    { label: '总报告数', value: stats?.total_reports ?? 0, icon: FileText, change: stats?.trends?.total_reports ?? 0 },
    { label: '今日生成数', value: stats?.today_reports ?? 0, icon: Calendar, change: stats?.trends?.today_reports ?? 0 },
    { label: '运行中任务', value: stats?.running_tasks ?? 0, icon: Clock, change: stats?.trends?.running_tasks ?? 0 },
    { label: '失败任务', value: stats?.failed_tasks ?? 0, icon: AlertCircle, change: stats?.trends?.failed_tasks ?? 0 },
  ]

  const subStats = [
    { label: '平均生成耗时', value: stats?.avg_duration || '-', icon: Clock },
    { label: '待处理失败', value: stats?.pending_failures ?? 0, icon: AlertTriangle },
    { label: 'Token 使用量', value: stats?.total_tokens?.toLocaleString() || '0', icon: Activity },
  ]

  return (
    <div className="space-y-8">
      <h1 className="text-2xl font-semibold tracking-tight text-foreground">管理仪表盘</h1>

      <div className="grid grid-cols-2 gap-4 xl:grid-cols-5">
        {mainStats.map((stat) => (
          <div key={stat.label} className="rounded-xl border border-border bg-card p-6">
            <div className="flex items-center justify-between">
              <IconFrame icon={stat.icon} iconClassName="text-muted-foreground" />
              {stat.change !== 0 && (
                <div className={`flex items-center gap-1 text-xs ${stat.change >= 0 ? 'text-success' : 'text-destructive'}`}>
                  <IconFrame icon={stat.change >= 0 ? TrendUp : TrendDown} />
                  <span>
                    {stat.change >= 0 ? '+' : ''}
                    {stat.change}
                  </span>
                </div>
              )}
            </div>
            <p className="mt-3 text-2xl font-semibold text-card-foreground">{isLoading ? '-' : stat.value}</p>
            <p className="mt-1 text-xs text-muted-foreground">{stat.label}</p>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {subStats.map((stat) => (
          <div key={stat.label} className="flex items-center gap-4 rounded-xl border border-border bg-card p-6">
            <IconFrame icon={stat.icon} iconClassName="text-muted-foreground" />
            <div>
              <p className="text-xs text-muted-foreground">{stat.label}</p>
              <p className="mt-1 text-[18px] font-semibold text-card-foreground">{isLoading ? '-' : stat.value}</p>
            </div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <div className="rounded-xl border border-border bg-card">
          <div className="border-b border-border px-6 py-4">
            <h2 className="text-[18px] font-semibold text-card-foreground">Token 使用量趋势（近 7 天）</h2>
          </div>
          <div className="p-6">
            {tokenTrend && tokenTrend.length > 0 ? (
              <ResponsiveContainer width="100%" height={250}>
                <LineChart data={tokenTrend}>
                  <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" />
                  <XAxis dataKey="date" tick={{ fontSize: 12, fill: 'hsl(var(--muted-foreground))' }} axisLine={{ stroke: 'hsl(var(--border))' }} />
                  <YAxis tick={{ fontSize: 12, fill: 'hsl(var(--muted-foreground))' }} axisLine={{ stroke: 'hsl(var(--border))' }} />
                  <Tooltip
                    contentStyle={{
                      borderRadius: '8px',
                      border: '1px solid hsl(var(--border))',
                      background: 'hsl(var(--popover))',
                      color: 'hsl(var(--popover-foreground))',
                      fontSize: '12px',
                    }}
                  />
                  <Line type="monotone" dataKey="tokens" stroke="hsl(var(--primary))" strokeWidth={2} dot={{ r: 3, fill: 'hsl(var(--primary))' }} />
                </LineChart>
              </ResponsiveContainer>
            ) : (
              <div className="flex h-[250px] items-center justify-center text-sm text-muted-foreground">
                暂无 Token 使用数据
              </div>
            )}
          </div>
        </div>

        <div className="rounded-xl border border-border bg-card">
          <div className="flex items-center justify-between border-b border-border px-6 py-4">
            <h2 className="text-[18px] font-semibold text-card-foreground">最近失败任务</h2>
            <Link to="/admin/tasks" className="inline-flex items-center gap-1 text-xs text-primary hover:underline">
              <span>查看全部</span>
              <IconFrame icon={ChevronRight} />
            </Link>
          </div>
          <div>
            {failedLoading ? (
              <div className="space-y-3 p-6">
                {[...Array(3)].map((_, i) => (
                  <Skeleton key={i} className="h-12 w-full" />
                ))}
              </div>
            ) : failedTasks && failedTasks.length > 0 ? (
              <div className="divide-y divide-border">
                {failedTasks.map((task) => (
                  <div key={task.id} className="group flex items-center justify-between gap-4 px-6 py-4">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-card-foreground">{task.title}</p>
                      <p className="mt-1 truncate text-xs text-muted-foreground">
                        {formatDateTime(task.failed_at)}
                        {task.error_msg ? ` · ${task.error_msg}` : ''}
                      </p>
                    </div>
                    <Link
                      to={`/reports/${task.id}`}
                      className="shrink-0 text-xs text-primary opacity-0 transition-opacity hover:underline group-hover:opacity-100 group-focus-within:opacity-100"
                    >
                      查看详情
                    </Link>
                  </div>
                ))}
              </div>
            ) : (
              <div className="flex h-[250px] items-center justify-center text-sm text-muted-foreground">
                暂无失败任务
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

import { useState } from 'react'
import { Link } from 'react-router-dom'
import Add from 'reicon-react/icons/Add'
import DocumentText from 'reicon-react/icons/DocumentText'
import TickCircle from 'reicon-react/icons/TickCircle'
import Clock from 'reicon-react/icons/Clock'
import XCircle from 'reicon-react/icons/XCircle'
import ArrowRight from 'reicon-react/icons/ArrowRight'
import { useReports, useReportStats } from '@/api/queries'
import { useDeleteReport, useStopReport, useResumeReport } from '@/api/mutations'
import { Skeleton } from '@/components/ui/skeleton'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/dialog'
import { IconFrame } from '@/components/ui/IconFrame'
import { ReportTable } from '@/components/reports/ReportTable'
import { toast } from '@/lib/toast'

const statCards = [
  { key: 'total', label: '总报告数', icon: DocumentText },
  { key: 'completed', label: '已完成', icon: TickCircle },
  { key: 'running', label: '生成中', icon: Clock },
  { key: 'failed', label: '失败', icon: XCircle },
] as const

export default function DashboardPage() {
  const { data: reportsData, isLoading: reportsLoading } = useReports(1, 5)
  const { data: stats, isLoading: statsLoading } = useReportStats()
  const deleteMutation = useDeleteReport()
  const stopMutation = useStopReport()
  const resumeMutation = useResumeReport()
  const [confirm, setConfirm] = useState<{ kind: 'stop' | 'delete'; id: number } | null>(null)
  const reports = Array.isArray(reportsData?.items) ? reportsData.items : []

  const handleResume = (id: number) => {
    resumeMutation.mutate(id, {
      onSuccess: (resp) =>
        toast.success(
          resp?.status === 'awaiting_approval' ? '已恢复至大纲确认，请审阅后继续' : '断点续跑已启动'
        ),
      onError: () => toast.error('断点续跑启动失败'),
    })
  }

  const handleConfirm = async () => {
    if (!confirm) return
    try {
      if (confirm.kind === 'delete') {
        await deleteMutation.mutateAsync(confirm.id)
        toast.success('报告已删除')
      } else {
        await stopMutation.mutateAsync(confirm.id)
        toast.success('已发送停止指令')
      }
    } catch {
      toast.error(confirm.kind === 'delete' ? '删除失败' : '停止失败')
    } finally {
      setConfirm(null)
    }
  }

  return (
    <div className="flex flex-1 flex-col gap-8">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold tracking-tight text-foreground">仪表盘</h1>
        <Link to="/reports/new">
          <Button className="gap-2">
            <IconFrame icon={Add} />
            <span>创建新报告</span>
          </Button>
        </Link>
      </div>

      <div className="grid gap-4 md:grid-cols-4">
        {statCards.map((card) => (
          <div
            key={card.key}
            className="flex items-center justify-between rounded-xl border border-border bg-card p-6"
          >
            <div>
              <p className="text-sm text-muted-foreground">{card.label}</p>
              <p className="mt-2 text-3xl font-semibold tracking-tight text-foreground">
                {statsLoading ? '-' : (stats?.[card.key] ?? 0)}
              </p>
            </div>
            <IconFrame icon={card.icon} iconClassName="text-muted-foreground" />
          </div>
        ))}
      </div>

      <div className="flex flex-1 flex-col gap-4">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold tracking-tight text-foreground">最近报告</h2>
          <Link
            to="/reports"
            className="inline-flex items-center gap-1 text-sm text-primary hover:underline"
          >
            <span>查看全部</span>
            <IconFrame icon={ArrowRight} />
          </Link>
        </div>
        <div className="flex-1 overflow-hidden rounded-xl border border-border bg-card">
          {reportsLoading ? (
            <div className="space-y-3 p-6">
              {[...Array(5)].map((_, i) => (
                <Skeleton key={i} className="h-12 w-full" />
              ))}
            </div>
          ) : (
            <ReportTable
              reports={reports}
              onStop={(id) => setConfirm({ kind: 'stop', id })}
              onResume={handleResume}
              onDelete={(id) => setConfirm({ kind: 'delete', id })}
            />
          )}
        </div>
      </div>

      <ConfirmDialog
        open={confirm?.kind === 'delete'}
        onClose={() => setConfirm(null)}
        onConfirm={handleConfirm}
        title="删除报告"
        description="删除后不可恢复，报告及其所有产物文件将一并移除。确定删除？"
        confirmText="删除"
        destructive
        loading={deleteMutation.isPending}
      />
      <ConfirmDialog
        open={confirm?.kind === 'stop'}
        onClose={() => setConfirm(null)}
        onConfirm={handleConfirm}
        title="停止生成"
        description="停止后已完成步骤的进度会保留，可随时通过「继续」断点续跑。确定停止？"
        confirmText="停止"
        loading={stopMutation.isPending}
      />
    </div>
  )
}

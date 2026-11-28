import { Link } from 'react-router-dom'
import DocumentText from 'reicon-react/icons/DocumentText'
import Eye from 'reicon-react/icons/Eye'
import Play3 from 'reicon-react/icons/Play3'
import StopCircle3 from 'reicon-react/icons/StopCircle3'
import Trash3 from 'reicon-react/icons/Trash3'
import type { ReportTask } from '@/types'
import { StatusBadge } from '@/components/ui/StatusBadge'
import { Button } from '@/components/ui/button'
import { IconFrame } from '@/components/ui/IconFrame'
import { formatDateTime } from '@/lib/utils'
import { modeLabel } from '@/lib/constants'

interface ReportTableProps {
  reports: ReportTask[]
  onStop?: (id: number) => void
  onDelete?: (id: number) => void
  onResume?: (id: number) => void
}

/** 报告表格：次要行内操作按钮按意图（hover/focus-within）显示 */
export function ReportTable({ reports, onStop, onDelete, onResume }: ReportTableProps) {
  if (reports.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-3 py-16 text-muted-foreground">
        <IconFrame icon={DocumentText} />
        <p className="text-sm">暂无报告</p>
      </div>
    )
  }

  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="border-b border-border text-left text-sm font-medium text-muted-foreground">
          <th className="px-6 py-4">标题</th>
          <th className="px-6 py-4">生成模式</th>
          <th className="px-6 py-4">状态</th>
          <th className="px-6 py-4">创建时间</th>
          <th className="px-6 py-4">更新时间</th>
          <th className="w-1 whitespace-nowrap px-6 py-4 text-center">操作</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-border">
        {reports.map((report) => {
          const stoppable =
            report.status === 'running' ||
            report.status === 'planning' ||
            report.status === 'pending' ||
            report.status === 'awaiting_approval'
          const resumable = report.status === 'cancelled' || report.status === 'failed'
          return (
            <tr key={report.id} className="group transition-colors hover:bg-accent/50">
              <td className="max-w-0 truncate px-6 py-4 font-medium text-foreground" style={{ maxWidth: '22rem' }}>
                <Link to={`/reports/${report.id}`} className="hover:text-primary hover:underline">
                  {report.title}
                </Link>
              </td>
              <td className="whitespace-nowrap px-6 py-4 text-muted-foreground">{modeLabel(report.mode)}</td>
              <td className="whitespace-nowrap px-6 py-4">
                <StatusBadge status={report.status} />
              </td>
              <td className="whitespace-nowrap px-6 py-4 text-muted-foreground">{formatDateTime(report.created_at)}</td>
              <td className="whitespace-nowrap px-6 py-4 text-muted-foreground">{formatDateTime(report.updated_at)}</td>
              <td className="w-1 whitespace-nowrap px-6 py-4">
                <div className="flex items-center justify-center gap-2 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
                  <Link to={`/reports/${report.id}`}>
                    <Button variant="ghost" size="sm" className="gap-1 px-2">
                      <IconFrame icon={Eye} />
                      <span>查看</span>
                    </Button>
                  </Link>
                  {stoppable && onStop && (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="gap-1 px-2 text-warning hover:text-warning"
                      onClick={() => onStop(report.id)}
                    >
                      <IconFrame icon={StopCircle3} />
                      <span>停止</span>
                    </Button>
                  )}
                  {resumable && onResume && (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="gap-1 px-2 text-success hover:text-success"
                      onClick={() => onResume(report.id)}
                    >
                      <IconFrame icon={Play3} />
                      <span>继续</span>
                    </Button>
                  )}
                  {onDelete && (
                    <Button
                      variant="ghost"
                      size="icon"
                      className="text-muted-foreground hover:text-destructive"
                      onClick={() => onDelete(report.id)}
                      title="删除"
                    >
                      <IconFrame icon={Trash3} />
                    </Button>
                  )}
                </div>
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

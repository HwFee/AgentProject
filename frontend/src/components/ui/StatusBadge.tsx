import { cn } from '@/lib/utils'
import { STATUS_LABELS, STATUS_TONES } from '@/lib/constants'

const toneClasses: Record<string, string> = {
  success: 'bg-success/10 text-success',
  warning: 'bg-warning/10 text-warning',
  destructive: 'bg-destructive/10 text-destructive',
  info: 'bg-primary/10 text-primary',
  muted: 'bg-muted text-muted-foreground',
}

/** 任务/步骤状态徽章：4px 栅格高、文字严格垂直水平居中 */
export function StatusBadge({ status, className }: { status: string; className?: string }) {
  const tone = STATUS_TONES[status] || 'muted'
  return (
    <span
      className={cn(
        'inline-flex h-6 items-center justify-center rounded-full px-3 text-xs font-medium leading-none',
        toneClasses[tone],
        className
      )}
    >
      {STATUS_LABELS[status] || status}
    </span>
  )
}

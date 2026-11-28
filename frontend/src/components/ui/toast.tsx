import AlertCircle from 'reicon-react/icons/AlertCircle'
import TickCircle from 'reicon-react/icons/TickCircle'
import InfoCircle from 'reicon-react/icons/InfoCircle'
import X from 'reicon-react/icons/X'
import { IconFrame, type UniformIconProps } from './IconFrame'
import { useToastStore, type ToastKind } from '@/lib/toast'
import { cn } from '@/lib/utils'
import type { ComponentType } from 'react'

const icons: Record<ToastKind, ComponentType<UniformIconProps>> = {
  success: TickCircle,
  error: AlertCircle,
  info: InfoCircle,
}

const toneClasses: Record<ToastKind, string> = {
  success: 'text-success',
  error: 'text-destructive',
  info: 'text-primary',
}

export function Toaster() {
  const { toasts, dismiss } = useToastStore()
  if (toasts.length === 0) return null
  return (
    <div className="pointer-events-none fixed bottom-6 right-6 z-[100] flex w-80 flex-col gap-2">
      {toasts.map((t) => {
        const Icon = icons[t.kind]
        return (
          <div
            key={t.id}
            className="pointer-events-auto flex items-center gap-2 rounded-xl border border-border bg-card px-4 py-3"
          >
            <IconFrame icon={Icon} iconClassName={cn(toneClasses[t.kind])} />
            <p className="flex-1 text-sm text-card-foreground">{t.message}</p>
            <button
              type="button"
              onClick={() => dismiss(t.id)}
              className="flex h-6 w-6 items-center justify-center rounded-lg text-muted-foreground hover:text-foreground"
              aria-label="关闭"
            >
              <IconFrame icon={X} />
            </button>
          </div>
        )
      })}
    </div>
  )
}

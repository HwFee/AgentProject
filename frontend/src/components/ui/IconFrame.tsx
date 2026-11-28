import type { ComponentType } from 'react'
import { cn } from '@/lib/utils'

export interface UniformIconProps {
  size?: number | string
  strokeWidth?: number | string
  className?: string
}

/** 统一图标框架：24px × 24px 透明容器 + 18px 图标 + 1.5px 描边 */
export function IconFrame({
  icon: Icon,
  className,
  iconClassName,
}: {
  icon: ComponentType<UniformIconProps>
  className?: string
  iconClassName?: string
}) {
  return (
    <span className={cn('inline-flex h-6 w-6 shrink-0 items-center justify-center', className)}>
      <Icon size="1.125rem" strokeWidth={1.5} className={iconClassName} />
    </span>
  )
}

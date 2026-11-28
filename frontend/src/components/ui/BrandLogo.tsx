import { cn } from '@/lib/utils'

interface BrandLogoProps {
  size?: 'sm' | 'lg'
  className?: string
}

/** 自定义极简品牌图标（替换默认几何图标） */
export function BrandLogo({ size = 'sm', className }: BrandLogoProps) {
  return (
    <img
      src="/brand-icon.png"
      alt="Report Studio"
      className={cn(
        'shrink-0 select-none object-cover',
        size === 'lg' ? 'h-12 w-12 rounded-2xl' : 'h-8 w-8 rounded-lg',
        className
      )}
    />
  )
}

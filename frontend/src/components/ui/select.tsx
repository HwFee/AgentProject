import { useEffect, useRef, useState } from 'react'
import Check from 'reicon-react/icons/Check'
import ChevronDown from 'reicon-react/icons/ChevronDown'
import { IconFrame } from './IconFrame'
import { cn } from '@/lib/utils'

export interface SelectOption {
  value: string
  label: string
}

interface SelectProps {
  value: string
  onChange: (value: string) => void
  options: SelectOption[]
  size?: 'sm' | 'md'
  className?: string
  placeholder?: string
}

/** 轻量下拉选择：4px 栅格、垂直严格居中、支持 sm/md 两档高度 */
export function Select({
  value,
  onChange,
  options,
  size = 'md',
  className,
  placeholder,
}: SelectProps) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  const current = options.find((o) => o.value === value)
  const isSm = size === 'sm'

  return (
    <div className={cn('relative', className)} ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className={cn(
          'flex w-full items-center justify-between gap-2 rounded-lg border border-input bg-card text-sm text-foreground transition-colors hover:border-ring/50 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring',
          isSm ? 'h-9 px-3 font-medium' : 'h-10 px-3'
        )}
      >
        <span className={cn('truncate leading-none', !current && 'text-muted-foreground')}>
          {current?.label || placeholder || '请选择'}
        </span>
        <IconFrame
          icon={ChevronDown}
          iconClassName={cn('text-muted-foreground transition-transform', open && 'rotate-180')}
        />
      </button>
      {open && (
        <div className="absolute left-0 top-full z-50 mt-1 max-h-60 min-w-full w-max max-w-xs overflow-y-auto rounded-xl border border-border bg-popover py-1">
          {options.map((option) => (
            <button
              key={option.value}
              type="button"
              onClick={() => {
                onChange(option.value)
                setOpen(false)
              }}
              className={cn(
                'flex w-full items-center justify-between gap-2 whitespace-nowrap px-3 py-2 text-sm transition-colors hover:bg-accent',
                option.value === value ? 'font-medium text-foreground' : 'text-muted-foreground'
              )}
            >
              <span className="truncate">{option.label}</span>
              {option.value === value && <IconFrame icon={Check} iconClassName="text-primary" />}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

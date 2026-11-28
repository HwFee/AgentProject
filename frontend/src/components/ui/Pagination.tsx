import { useState, useRef, useEffect } from 'react'
import ChevronLeft from 'reicon-react/icons/ChevronLeft'
import ChevronRight from 'reicon-react/icons/ChevronRight'
import ChevronDown from 'reicon-react/icons/ChevronDown'
import { Button } from './button'
import { IconFrame } from './IconFrame'

interface PaginationProps {
  page: number
  pageSize: number
  total: number
  onPageChange: (page: number) => void
  onPageSizeChange: (size: number) => void
}

function getPageRange(current: number, total: number): (number | string)[] {
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1)
  const pages: (number | string)[] = [1]
  if (current > 3) pages.push('...')
  const start = Math.max(2, current - 1)
  const end = Math.min(total - 1, current + 1)
  for (let i = start; i <= end; i++) pages.push(i)
  if (current < total - 2) pages.push('...')
  pages.push(total)
  return pages
}

const pageSizeOptions = [
  { value: 5, label: '5条/页' },
  { value: 10, label: '10条/页' },
  { value: 20, label: '20条/页' },
  { value: 50, label: '50条/页' },
]

export function Pagination({ page, pageSize, total, onPageChange, onPageSizeChange }: PaginationProps) {
  const safePageSize = pageSize > 0 ? pageSize : pageSizeOptions[0].value
  const safeTotal = Number.isFinite(total) ? total : 0
  const totalPages = Math.max(1, Math.ceil(safeTotal / safePageSize))
  const pages = getPageRange(page, totalPages)
  const [open, setOpen] = useState(false)
  const dropdownRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  const currentLabel = pageSizeOptions.find((o) => o.value === pageSize)?.label || `${pageSize}条/页`

  return (
    <div className="flex items-center justify-between border-t border-border px-6 py-4">
      <div className="text-sm text-muted-foreground">共 {safeTotal} 条</div>
      <div className="flex items-center gap-2">
        <Button variant="outline" size="icon" onClick={() => onPageChange(page - 1)} disabled={page <= 1}>
          <IconFrame icon={ChevronLeft} />
        </Button>
        {pages.map((p, i) =>
          p === '...' ? (
            <span key={`ellipsis-${i}`} className="px-2 text-sm text-muted-foreground">
              ...
            </span>
          ) : (
            <Button
              key={p}
              variant={p === page ? 'default' : 'outline'}
              size="sm"
              onClick={() => onPageChange(p as number)}
              className="min-w-8 px-3"
            >
              {p}
            </Button>
          )
        )}
        <Button variant="outline" size="icon" onClick={() => onPageChange(page + 1)} disabled={page >= totalPages}>
          <IconFrame icon={ChevronRight} />
        </Button>
      </div>
      <div className="relative" ref={dropdownRef}>
        <button
          type="button"
          onClick={() => setOpen(!open)}
          className="flex h-9 items-center gap-2 rounded-lg border border-input bg-card px-3 text-sm text-foreground transition-colors hover:border-ring/50 focus:outline-none focus:ring-1 focus:ring-ring"
        >
          <span className="leading-none">{currentLabel}</span>
          <IconFrame
            icon={ChevronDown}
            iconClassName={`text-muted-foreground transition-transform ${open ? 'rotate-180' : ''}`}
          />
        </button>
        {open && (
          <div className="absolute bottom-full right-0 z-50 mb-1 min-w-full w-max rounded-xl border border-border bg-popover py-1">
            {pageSizeOptions.map((option) => (
              <button
                key={option.value}
                type="button"
                onClick={() => {
                  onPageSizeChange(option.value)
                  setOpen(false)
                }}
                className={`flex w-full items-center whitespace-nowrap px-3 py-2 text-xs hover:bg-accent ${
                  option.value === pageSize ? 'font-medium text-foreground' : 'text-muted-foreground'
                }`}
              >
                {option.label}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

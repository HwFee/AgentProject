import { useMemo, useState } from 'react'
import { diffLines } from 'diff'
import RotateLeft from 'reicon-react/icons/RotateLeft'
import type { ArtifactVersion } from '@/types'
import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/select'
import { IconFrame } from '@/components/ui/IconFrame'
import { cn, formatDateTime } from '@/lib/utils'

interface VersionDiffViewProps {
  versions: ArtifactVersion[]
  currentVersionId?: number
  restoring: boolean
  onRestoreVersion: (versionId: number) => void
}

/** 任意历史版本逐行 Diff 对比与一键恢复 */
export function VersionDiffView({
  versions,
  currentVersionId,
  restoring,
  onRestoreVersion,
}: VersionDiffViewProps) {
  const sorted = useMemo(
    () => [...versions].sort((a, b) => b.version - a.version),
    [versions]
  )
  const [leftId, setLeftId] = useState<number>(() => sorted[1]?.id || sorted[0]?.id || 0)
  const [rightId, setRightId] = useState<number>(() => sorted[0]?.id || 0)

  const leftVer = sorted.find((v) => v.id === leftId) || sorted[1] || sorted[0]
  const rightVer = sorted.find((v) => v.id === rightId) || sorted[0]

  const versionOptions = useMemo(
    () =>
      sorted.map((v) => ({
        value: String(v.id),
        label: `v${v.version} · ${v.change_reason || formatDateTime(v.created_at || '')}`,
      })),
    [sorted]
  )

  const parts = useMemo(() => {
    if (!leftVer || !rightVer) return []
    return diffLines(leftVer.content || '', rightVer.content || '')
  }, [leftVer, rightVer])

  if (sorted.length === 0) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
        暂无版本记录可供对比
      </div>
    )
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-6 py-3">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-muted-foreground">基准版本</span>
          <Select
            size="sm"
            value={String(leftVer?.id || '')}
            onChange={(val) => setLeftId(Number(val))}
            options={versionOptions}
            className="min-w-[200px]"
          />
          <span className="text-muted-foreground">对比版本</span>
          <Select
            size="sm"
            value={String(rightVer?.id || '')}
            onChange={(val) => setRightId(Number(val))}
            options={versionOptions}
            className="min-w-[200px]"
          />
        </div>

        {leftVer && leftVer.id !== currentVersionId && (
          <Button
            variant="outline"
            size="sm"
            disabled={restoring}
            onClick={() => onRestoreVersion(leftVer.id)}
            className="gap-2"
          >
            <IconFrame icon={RotateLeft} />
            恢复至 v{leftVer.version}
          </Button>
        )}
      </div>

      <div className="scrollbar-thin flex-1 overflow-y-auto p-6 font-mono text-xs leading-relaxed">
        {parts.map((part, idx) => (
          <pre
            key={idx}
            className={cn(
              'whitespace-pre-wrap break-words rounded-lg px-3 py-1',
              part.added && 'bg-success/15 text-foreground',
              part.removed && 'bg-destructive/15 text-destructive line-through',
              !part.added && !part.removed && 'text-muted-foreground'
            )}
          >
            {part.value}
          </pre>
        ))}
      </div>
    </div>
  )
}

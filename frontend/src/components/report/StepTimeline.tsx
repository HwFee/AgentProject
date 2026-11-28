import { memo, useState } from 'react'
import { Loader2 } from 'lucide-react'
import TickCircle from 'reicon-react/icons/TickCircle'
import XCircle from 'reicon-react/icons/XCircle'
import ChevronRight from 'reicon-react/icons/ChevronRight'
import RotateLeft from 'reicon-react/icons/RotateLeft'
import type { Artifact, ToolEvent } from '@/types'
import type { StepRow } from './model'
import { StatusBadge } from '@/components/ui/StatusBadge'
import { IconFrame } from '@/components/ui/IconFrame'
import { StepEventRow } from './StepEventRow'
import { DurationText } from './DurationText'
import { cn } from '@/lib/utils'

function StepMarker({ status }: { status: string }) {
  if (status === 'completed') return <IconFrame icon={TickCircle} iconClassName="text-success" />
  if (status === 'failed') return <IconFrame icon={XCircle} iconClassName="text-destructive" />
  if (status === 'cancelled') return <IconFrame icon={XCircle} iconClassName="text-muted-foreground" />
  if (status === 'running' || status === 'planning')
    return <IconFrame icon={Loader2} iconClassName="animate-spin text-primary" />
  return <span className="block h-3 w-3 rounded-full border-2 border-border bg-card" />
}

interface StepTimelineProps {
  steps: StepRow[]
  artifactsById: Map<number, Artifact>
  canRerun: boolean
  onRerun: (stepId: string) => void
  rerunningStep?: string | null
  onSelectArtifact: (event: ToolEvent, artifact?: Artifact) => void
}

export const StepTimeline = memo(function StepTimeline({
  steps,
  artifactsById,
  canRerun,
  onRerun,
  rerunningStep,
  onSelectArtifact,
}: StepTimelineProps) {
  const [expandedSteps, setExpandedSteps] = useState<Record<string, boolean>>({})

  return (
    <div className="relative pl-6">
      {steps.length > 1 && <div className="absolute bottom-4 left-2 top-4 w-px bg-border" />}
      <div className="space-y-1">
        {steps.map((step) => {
          const active = step.status === 'running' || step.status === 'planning'
          const expanded = expandedSteps[step.id] ?? active
          const totalTokens = step.tokenUsage?.total_tokens
          const isRerunning = rerunningStep === step.id
          return (
            <div key={step.id} className="relative">
              <span className="absolute -left-6 top-2 z-10 flex h-6 w-6 items-center justify-center bg-card">
                <StepMarker status={step.status} />
              </span>
              <div
                className={cn(
                  'group rounded-xl border border-transparent transition-colors',
                  expanded ? 'border-border bg-card' : 'hover:bg-accent/60'
                )}
              >
                <div
                  role="button"
                  tabIndex={0}
                  className="flex w-full cursor-pointer items-center gap-2 px-3 py-2 text-left"
                  onClick={() => setExpandedSteps((prev) => ({ ...prev, [step.id]: !expanded }))}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault()
                      setExpandedSteps((prev) => ({ ...prev, [step.id]: !expanded }))
                    }
                  }}
                >
                  <IconFrame
                    icon={ChevronRight}
                    iconClassName={cn('text-muted-foreground transition-transform', expanded && 'rotate-90')}
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-foreground">{step.name}</span>
                      <StatusBadge status={step.status} className="h-5 px-2 text-xs" />
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                      {step.events.length > 0 && (
                        <span>
                          {step.completedEvents}/{step.events.length} 事件
                        </span>
                      )}
                      {totalTokens ? <span>{totalTokens.toLocaleString()} tok</span> : null}
                    </div>
                  </div>
                  {canRerun && !active && (
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation()
                        onRerun(step.id)
                      }}
                      disabled={isRerunning}
                      className={cn(
                        'flex h-8 shrink-0 items-center gap-1 rounded-lg border border-border px-2 text-xs text-muted-foreground transition-all hover:bg-accent hover:text-foreground disabled:opacity-50',
                        isRerunning
                          ? 'opacity-100'
                          : 'opacity-0 group-hover:opacity-100 group-focus-within:opacity-100'
                      )}
                      title="重跑此步骤及其下游"
                    >
                      <IconFrame
                        icon={isRerunning ? Loader2 : RotateLeft}
                        iconClassName={isRerunning ? 'animate-spin' : undefined}
                      />
                      <span>重跑</span>
                    </button>
                  )}
                  <span className="shrink-0 text-xs text-muted-foreground">
                    <DurationText startedAt={step.startedAt} completedAt={step.completedAt} />
                  </span>
                </div>

                {expanded && step.events.length > 0 && (
                  <div className="border-t border-border px-3 pb-2">
                    <div className="divide-y divide-border">
                      {step.events.map((event) => (
                        <StepEventRow
                          key={event.id}
                          event={event}
                          artifact={event.artifact_id ? artifactsById.get(event.artifact_id) : undefined}
                          onSelectArtifact={onSelectArtifact}
                        />
                      ))}
                    </div>
                  </div>
                )}
                {expanded && step.events.length === 0 && (
                  <div className="border-t border-border px-3 py-2 text-xs text-muted-foreground">
                    暂无工具调用事件
                  </div>
                )}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
})

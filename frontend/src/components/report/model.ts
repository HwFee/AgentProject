import type { Artifact, PipelineStep, QualityScorecard, StepNodeStatus, TokenUsage, ToolEvent } from '@/types'
import { PIPELINE_STEP_LABELS, PIPELINE_STEP_ORDER } from '@/lib/constants'

export interface TocItem {
  id: string
  text: string
  level: number
}

export function slugifyHeading(text: string): string {
  return text
    .toLowerCase()
    .trim()
    .replace(/[^\w\u4e00-\u9fa5\s-]/g, '')
    .replace(/\s+/g, '-')
}

export function extractToc(markdown: string): TocItem[] {
  const items: TocItem[] = []
  const lines = markdown.split(/\r?\n/)
  let inFence = false
  for (const line of lines) {
    if (line.trim().startsWith('```')) {
      inFence = !inFence
      continue
    }
    if (inFence) continue
    const m = line.match(/^(#{1,3})\s+(.+)$/)
    if (m) {
      const level = m[1].length
      const text = m[2].replace(/[`*_[\]]/g, '').trim()
      if (text) items.push({ id: slugifyHeading(text), text, level })
    }
  }
  return items
}

export function parseScorecardFromMarkdown(md?: string): QualityScorecard | null {
  if (!md) return null
  const jsonMatch = md.match(/```json\s*(\{[\s\S]*?\})\s*```/)
  if (jsonMatch) {
    try {
      const parsed = JSON.parse(jsonMatch[1]) as QualityScorecard
      if (parsed && parsed.scores) return parsed
    } catch {
      // fallback to regex
    }
  }
  const scores: QualityScorecard['scores'] = {}
  const map: Array<[keyof QualityScorecard['scores'], RegExp]> = [
    ['requirement_match', /需求匹配度[：:]\s*(\d+)\s*\/\s*10/],
    ['content_depth', /内容深度[：:]\s*(\d+)\s*\/\s*10/],
    ['structure_quality', /结构质量[：:]\s*(\d+)\s*\/\s*10/],
    ['data_accuracy', /数据准确性[：:]\s*(\d+)\s*\/\s*10/],
    ['expression_quality', /表达质量[：:]\s*(\d+)\s*\/\s*10/],
  ]
  for (const [k, re] of map) {
    const m = md.match(re)
    if (m) scores[k] = Number(m[1])
  }
  const values = Object.values(scores).filter((v): v is number => typeof v === 'number')
  if (values.length === 0) return null
  const total = values.reduce((a, b) => a + b, 0)
  return {
    scores,
    total_score: total,
    verdict: md.toUpperCase().includes('NEEDS_REVISION') ? 'NEEDS_REVISION' : 'PASS',
  }
}

export interface StepRow {
  id: string
  name: string
  status: string
  modelUsed?: string
  tokenUsage?: TokenUsage | null
  startedAt?: string | null
  completedAt?: string | null
  events: ToolEvent[]
  completedEvents: number
  artifacts: Artifact[]
}

const statusPriority = (s: string) =>
  s === 'completed' ? 3 : s === 'running' || s === 'planning' ? 2 : s === 'failed' ? 0 : 1

export function buildStepRows({
  nodes,
  pipelineSteps,
  artifacts,
  toolEvents,
}: {
  nodes: StepNodeStatus[]
  pipelineSteps?: PipelineStep[]
  artifacts: Artifact[]
  toolEvents: ToolEvent[]
}): StepRow[] {
  const nodeByStep = new Map<string, StepNodeStatus>()
  for (const node of nodes) {
    const existing = nodeByStep.get(node.node_id)
    if (!existing || statusPriority(node.status) > statusPriority(existing.status)) {
      nodeByStep.set(node.node_id, node)
    }
  }

  const pipelineByStep = new Map<string, PipelineStep>()
  pipelineSteps?.forEach((step) => pipelineByStep.set(step.id, step))

  const eventsByStep = new Map<string, ToolEvent[]>()
  for (const event of toolEvents) {
    const list = eventsByStep.get(event.step_id) || []
    list.push(event)
    eventsByStep.set(event.step_id, list)
  }
  for (const list of eventsByStep.values()) {
    list.sort((a, b) => (a.sort_order || 0) - (b.sort_order || 0) || a.id - b.id)
  }

  const allStepIds = new Set<string>()
  pipelineSteps?.forEach((step) => allStepIds.add(step.id))
  nodes.forEach((node) => allStepIds.add(node.node_id))
  artifacts.forEach((art) => allStepIds.add(art.step_id))
  toolEvents.forEach((event) => allStepIds.add(event.step_id))

  const orderOf = (stepId: string) => {
    const pi = pipelineSteps?.findIndex((s) => s.id === stepId) ?? -1
    if (pi >= 0) return pi
    const ci = (PIPELINE_STEP_ORDER as readonly string[]).indexOf(stepId)
    return ci >= 0 ? 100 + ci : 200
  }

  return Array.from(allStepIds)
    .sort((a, b) => orderOf(a) - orderOf(b) || a.localeCompare(b))
    .map((stepId) => {
      const node = nodeByStep.get(stepId)
      const planned = pipelineByStep.get(stepId)
      const events = eventsByStep.get(stepId) || []
      const started = node?.started_at || planned?.started_at || events[0]?.started_at || events[0]?.completed_at
      const completed =
        node?.completed_at || planned?.completed_at || events[events.length - 1]?.completed_at
      return {
        id: stepId,
        name: planned?.name || PIPELINE_STEP_LABELS[stepId] || stepId,
        status: node?.status || planned?.status || (events.length ? 'completed' : 'pending'),
        modelUsed: node?.model_used,
        tokenUsage: node?.token_usage,
        startedAt: started,
        completedAt: completed,
        events,
        completedEvents: events.filter((event) => event.status === 'completed').length,
        artifacts: artifacts.filter((art) => art.step_id === stepId),
      }
    })
}

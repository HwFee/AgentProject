import Activity from 'reicon-react/icons/Activity'
import { useSkills } from '@/api/queries'
import { Skeleton } from '@/components/ui/skeleton'
import { IconFrame } from '@/components/ui/IconFrame'
import { PIPELINE_STEP_LABELS, PIPELINE_STEP_ORDER } from '@/lib/constants'

const STEP_SKILL_IDS: Record<string, string> = {
  requirement_intake: 'requirement.intake',
  outline_plan: 'planning.outline',
  research_collect: 'research.collect',
  data_analyze: 'data.analyze',
  draft_report: 'writing.draft_report',
  de_ai_polish: 'writing.de_ai_polish',
  quality_check: 'review.quality_check',
  export_files: 'export.report_files',
}

export default function AdminAgentsPage() {
  const { data: skills, isLoading } = useSkills()
  const skillByIds = new Map((skills || []).map((s) => [s.skill_id, s]))

  return (
    <div className="space-y-8">
      <h1 className="text-2xl font-semibold tracking-tight text-foreground">Skill Pipeline</h1>

      <section className="rounded-xl border border-border bg-card">
        <div className="border-b border-border px-6 py-4">
          <h2 className="text-[18px] font-semibold text-card-foreground">Pipeline 执行流程</h2>
        </div>
        <div className="p-6">
          <div className="flex flex-wrap items-center gap-3">
            {PIPELINE_STEP_ORDER.map((stepId, index) => {
              const skill = skillByIds.get(STEP_SKILL_IDS[stepId])
              return (
                <div key={stepId} className="flex items-center gap-3">
                  <div className="flex flex-col items-start px-3 py-2">
                    <div className="text-sm font-medium text-card-foreground">
                      {skill?.name || PIPELINE_STEP_LABELS[stepId]}
                    </div>
                    <div className="mt-1 text-xs text-muted-foreground">{stepId}</div>
                    <span className="mt-1 text-xs text-muted-foreground">
                      {STEP_SKILL_IDS[stepId]}
                    </span>
                  </div>
                  {index < PIPELINE_STEP_ORDER.length - 1 && <div className="h-6 w-px bg-border" />}
                </div>
              )
            })}
          </div>
        </div>
      </section>

      <section className="rounded-xl border border-border bg-card">
        <div className="border-b border-border px-6 py-4">
          <h2 className="text-[18px] font-semibold text-card-foreground">Skill 注册表</h2>
        </div>
        <div>
          {isLoading ? (
            <div className="space-y-3 p-6">
              {[...Array(6)].map((_, i) => (
                <Skeleton key={i} className="h-12 w-full" />
              ))}
            </div>
          ) : (
            <div className="divide-y divide-border">
              {(skills || []).map((skill) => (
                <div
                  key={skill.skill_id}
                  className="flex items-center justify-between gap-4 px-6 py-4"
                >
                  <div className="flex min-w-0 items-center gap-3">
                    <IconFrame icon={Activity} iconClassName="text-muted-foreground" />
                    <div className="min-w-0">
                      <p className="text-sm font-medium text-card-foreground">{skill.name}</p>
                      <p className="mt-1 truncate text-xs text-muted-foreground">{skill.description || skill.skill_id}</p>
                    </div>
                  </div>
                  <span className="shrink-0 text-xs text-muted-foreground">
                    {skill.skill_id}
                  </span>
                </div>
              ))}
              {(skills || []).length === 0 && (
                <p className="py-12 text-center text-sm text-muted-foreground">暂无注册的 Skill</p>
              )}
            </div>
          )}
        </div>
      </section>
    </div>
  )
}

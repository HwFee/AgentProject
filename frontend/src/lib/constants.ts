import type { ReportMode } from '@/types'

/**
 * 全局文案单点真相：状态 / 模式 / 流水线步骤的中文标签。
 */

export const SYSTEM_NAME = '基于 Agent 的技术报告生成系统'
export const SYSTEM_NAME_SHORT = 'Report Studio'

export type TaskStatus =
  | 'pending'
  | 'planning'
  | 'awaiting_approval'
  | 'running'
  | 'completed'
  | 'failed'
  | 'cancelled'

export const STATUS_LABELS: Record<string, string> = {
  pending: '排队中',
  planning: '规划中',
  awaiting_approval: '待确认大纲',
  running: '生成中',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

export const STATUS_TONES: Record<string, 'success' | 'warning' | 'destructive' | 'info' | 'muted'> = {
  pending: 'muted',
  planning: 'info',
  awaiting_approval: 'warning',
  running: 'warning',
  completed: 'success',
  failed: 'destructive',
  cancelled: 'muted',
}

export const MODE_LABELS: Record<ReportMode, string> = {
  generate: '深度生成',
  template: '模板套写',
  reference: '资料研报',
  edit: '原稿精修',
}

export const MODE_DESCRIPTIONS: Record<ReportMode, string> = {
  generate: '全网 DeepSeek 检索 + 正文抓取 + 大纲规划 + 分章节深度成稿。',
  template: '严格遵循指定模板附件的章节结构填充专业研究内容。',
  reference: '以您上传的附件为核心证据来源，严控幻觉并保留清晰溯源。',
  edit: '跳过大纲与外网检索，直接基于原稿与修改诉求定向精修润色。',
}

export const REPORT_MODES: ReportMode[] = ['generate', 'template', 'reference', 'edit']

export const PIPELINE_STEP_ORDER = [
  'requirement_intake',
  'outline_plan',
  'research_collect',
  'data_analyze',
  'draft_report',
  'de_ai_polish',
  'quality_check',
  'export_files',
] as const

export const PIPELINE_STEP_LABELS: Record<string, string> = {
  requirement_intake: '需求理解',
  outline_plan: '生成大纲',
  research_collect: '资料收集',
  data_analyze: '数据分析',
  draft_report: '撰写初稿',
  de_ai_polish: '去 AI 化润色',
  quality_check: '质量检查',
  export_files: '导出文件',
}

export const TOOL_EVENT_LABELS: Record<string, string> = {
  analyze_requirement: '解析需求',
  search: '搜索资料',
  read_url: '抓取网页',
  read_file: '读取附件',
  create_file: '生成产物',
  edit_file: '编辑润色',
  analyze_data: '沙箱分析',
  generate_chart: '生成图表',
  review: '质量检查',
  export_pdf: '导出 PDF',
  export_docx: '导出 DOCX',
  skill_execution: '扩展技能',
}

export function statusLabel(status: string): string {
  return STATUS_LABELS[status] || status
}

export function modeLabel(mode?: string): string {
  return (mode && MODE_LABELS[mode as ReportMode]) || mode || '-'
}

export function stepLabel(stepId: string): string {
  return PIPELINE_STEP_LABELS[stepId] || stepId
}

/**
 * API 类型定义 —— 对齐 docs/api-contract.md 与 docs/upgrade-blueprint.md
 */

export interface User {
  id: number
  username: string
  email: string
  is_admin: boolean
}

export type ReportMode = 'generate' | 'template' | 'reference' | 'edit'

export type ReportTaskStatus =
  | 'pending'
  | 'planning'
  | 'awaiting_approval'
  | 'running'
  | 'completed'
  | 'failed'
  | 'cancelled'

export interface Attachment {
  id: number
  filename: string
  file_type: string
  status: 'pending' | 'parsing' | 'parsed' | 'failed'
  parsed_length?: number
}

export interface TokenUsage {
  prompt_tokens?: number
  completion_tokens?: number
  total_tokens?: number
}

export interface StepNodeStatus {
  node_id: string
  agent_type?: string
  model_used?: string
  status: 'pending' | 'running' | 'completed' | 'failed' | string
  started_at?: string | null
  completed_at?: string | null
  input_data?: Record<string, unknown>
  output_data?: {
    content?: string
    sources?: { link: string; title: string }[]
    [key: string]: unknown
  }
  token_usage?: TokenUsage | null
}

export interface ReportStatus {
  id: number
  status: string
  mode: ReportMode
  progress?: {
    current_step: string | null
    total_steps: number
    completed_steps: number
  }
  nodes: StepNodeStatus[]
  attachments: Attachment[]
}

export interface ReportGenerateResponse {
  task_id: number
  status: string
  message: string
}

export interface ReportTask {
  id: number
  user_id: number
  title: string
  requirement: string
  status: ReportTaskStatus
  mode?: ReportMode
  template_file_id?: number | null
  dag_plan?: Record<string, unknown>
  model_routing?: string
  final_report_md?: string
  pdf_path?: string | null
  docx_path?: string | null
  error_msg?: string
  created_at: string
  updated_at: string
}

export interface ArtifactVersion {
  id: number
  version: number
  content?: string
  content_hash?: string
  change_reason?: string
  created_by?: string
  source_type?:
    | 'initial_generation'
    | 'skill_rerun'
    | 'user_edit'
    | 'chat_edit'
    | 'inline_edit'
    | 'outline_approval'
    | 'quality_revision'
    | 'export'
  source_step_id?: string | null
  extra_metadata?: Record<string, unknown> | null
  created_at?: string
}

export interface Artifact {
  id: number
  report_id: number
  step_id: string
  skill_id: string
  logical_name: string
  filename: string
  artifact_type: string
  current_version_id?: number
  current_version?: ArtifactVersion
  version_count?: number
  created_at: string
  updated_at: string
}

export interface ToolEvent {
  id: number
  report_id: number
  step_id: string
  skill_id: string
  event_type: string
  title: string
  description?: string
  status: string
  input_data?: Record<string, unknown>
  output_data?: Record<string, unknown>
  artifact_id?: number | null
  artifact_version_id?: number | null
  started_at?: string | null
  completed_at?: string | null
  sort_order?: number
}

export interface ReportChatMessage {
  id: number
  report_id: number
  role: 'user' | 'assistant' | 'system' | string
  content: string
  action_type?: string | null
  target_step_id?: string | null
  target_artifact_id?: number | null
  selection_context?: {
    selected_text?: string
    before_context?: string
    after_context?: string
  } | null
  status: 'pending' | 'streaming' | 'completed' | 'failed' | string
  result_meta?: Record<string, unknown> | null
  created_at: string
}

export interface ReportSource {
  id: number
  report_id: number
  citation_index: number
  title: string
  url: string
  domain: string
  snippet?: string | null
  fetched_excerpt?: string | null
  step_id: string
}

export interface QualityScorecard {
  scores: {
    requirement_match?: number
    content_depth?: number
    structure_quality?: number
    data_accuracy?: number
    expression_quality?: number
  }
  total_score?: number | null
  verdict?: 'PASS' | 'NEEDS_REVISION' | string
  strengths?: string[]
  improvements?: string[]
  revision_instructions?: string[]
}

export interface ApiResponse<T> {
  status_code: number
  message: string
  data: T
}

export interface LoginRequest {
  username: string
  password: string
}

export interface RegisterRequest {
  username: string
  email: string
  password: string
}

export interface PaginatedResponse<T> {
  items: T[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export interface ReportStats {
  total: number
  completed: number
  running: number
  failed: number
}

export interface UserProfile {
  id: number
  username: string
  email: string
  role: string
  created_at: string
}

export interface AdminStats {
  total_users: number
  total_reports: number
  today_reports: number
  running_tasks: number
  failed_tasks: number
  avg_duration: string
  pending_failures: number
  total_tokens: number
  trends: Record<string, number>
}

export interface AdminTask {
  id: number
  title: string
  username: string
  status: string
  mode: string
  created_at: string
  updated_at: string
  error_msg?: string
}

export interface AdminUser {
  id: number
  username: string
  email: string
  role: string
  created_at: string
}

export interface TokenTrendPoint {
  date: string
  tokens: number
}

export interface PipelineStep {
  id: string
  name: string
  skill_id: string
  status: string
  started_at?: string | null
  completed_at?: string | null
}

export interface PipelineView {
  pipeline_id: string | null
  task_id: number
  status: string
  is_pipeline: boolean
  steps: PipelineStep[]
}

export interface ChatEditResponse {
  action: 'queued' | 'rerun' | 'edit_artifact' | 'edit_final_report' | 'inline_edit' | 'none' | string
  status?: string
  error?: string
  step_id?: string
  affected_steps?: string[]
  artifact_id?: number
  new_version?: number
  message_id?: number
  user_message_id?: number
  message?: string
  change_reason?: string
  rewritten_text?: string
}

export interface AdminFailedTask {
  id: number
  title: string
  failed_at?: string
  error_msg?: string
}

export interface SkillInfo {
  skill_id: string
  name: string
  description?: string
}

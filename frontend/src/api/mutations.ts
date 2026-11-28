import { useMutation, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'
import type {
  ApiResponse,
  ArtifactVersion,
  ChatEditResponse,
  LoginRequest,
  RegisterRequest,
  ReportChatMessage,
  ReportGenerateResponse,
  ReportMode,
  User,
} from '@/types'

function invalidateReportListsAndStats(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: ['reports'] })
  qc.invalidateQueries({ queryKey: ['reportStats'] })
  qc.invalidateQueries({ queryKey: ['adminTasks'] })
  qc.invalidateQueries({ queryKey: ['adminStats'] })
  qc.invalidateQueries({ queryKey: ['adminFailedTasks'] })
}

export function useCreateReport() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (payload: {
      title: string
      requirement: string
      mode: ReportMode
      autoApprove?: boolean
      autoTitle?: boolean
      templateFileIndex?: number | null
      files: File[]
    }) => {
      const formData = new FormData()
      formData.append('title', payload.title)
      formData.append('requirement', payload.requirement)
      formData.append('mode', payload.mode)
      formData.append('auto_approve', String(Boolean(payload.autoApprove)))
      formData.append('auto_title', String(Boolean(payload.autoTitle)))
      if (payload.templateFileIndex !== undefined && payload.templateFileIndex !== null) {
        formData.append('template_file_index', String(payload.templateFileIndex))
      }
      payload.files.forEach((file) => formData.append('files', file))
      const { data } = await apiClient.post<ApiResponse<ReportGenerateResponse>>(
        '/api/reports/generate',
        formData,
        { headers: { 'Content-Type': 'multipart/form-data' } }
      )
      return data.data
    },
    onSuccess: () => {
      invalidateReportListsAndStats(queryClient)
    },
  })
}

export function useDeleteReport() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (id: number) => {
      await apiClient.delete(`/api/reports/${id}`)
    },
    onSuccess: (_, id) => {
      queryClient.removeQueries({ queryKey: ['reports', 'detail', id] })
      invalidateReportListsAndStats(queryClient)
    },
  })
}

export function useStopReport() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (id: number) => {
      const { data } = await apiClient.post<ApiResponse<{ status: string }>>(`/api/reports/${id}/stop`)
      return data.data
    },
    onSuccess: (_, id) => {
      invalidateReportListsAndStats(queryClient)
      queryClient.invalidateQueries({ queryKey: ['reports', 'detail', id] })
      queryClient.invalidateQueries({ queryKey: ['report-status', id] })
    },
  })
}

export function useResumeReport() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (id: number) => {
      const { data } = await apiClient.post<ApiResponse<{ status: string; run_seq?: number }>>(
        `/api/reports/${id}/resume`
      )
      return data.data
    },
    onSuccess: (_, id) => {
      invalidateReportListsAndStats(queryClient)
      queryClient.invalidateQueries({ queryKey: ['reports', 'detail', id] })
      queryClient.invalidateQueries({ queryKey: ['report-status', id] })
      queryClient.invalidateQueries({ queryKey: ['report-pipeline', id] })
      queryClient.invalidateQueries({ queryKey: ['report-artifacts', id] })
      queryClient.invalidateQueries({ queryKey: ['tool-events', id] })
    },
  })
}

function invalidateReport(qc: ReturnType<typeof useQueryClient>, taskId: number) {
  invalidateReportListsAndStats(qc)
  qc.invalidateQueries({ queryKey: ['reports', 'detail', taskId] })
  qc.invalidateQueries({ queryKey: ['report-status', taskId] })
  qc.invalidateQueries({ queryKey: ['report-pipeline', taskId] })
  qc.invalidateQueries({ queryKey: ['report-artifacts', taskId] })
  qc.invalidateQueries({ queryKey: ['tool-events', taskId] })
  qc.invalidateQueries({ queryKey: ['chat-messages', taskId] })
}

export function useApproveOutline() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ taskId, outlineContent }: { taskId: number; outlineContent: string }) => {
      const { data } = await apiClient.post<ApiResponse<{ status: string }>>(
        `/api/reports/${taskId}/approve-outline`,
        { outline_content: outlineContent }
      )
      return data.data
    },
    onSuccess: (_, vars) => invalidateReport(qc, vars.taskId),
  })
}

export function useSaveArtifact() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({
      taskId,
      artifactId,
      content,
      changeReason,
    }: {
      taskId: number
      artifactId: number
      content: string
      changeReason?: string
    }) => {
      const { data } = await apiClient.put<ApiResponse<ArtifactVersion>>(
        `/api/reports/${taskId}/artifacts/${artifactId}`,
        { content, change_reason: changeReason }
      )
      return data.data
    },
    onSuccess: (_, vars) => {
      invalidateReport(qc, vars.taskId)
      qc.invalidateQueries({ queryKey: ['artifact-versions', vars.taskId, vars.artifactId] })
    },
  })
}

function appendOptimisticChatPair(
  qc: ReturnType<typeof useQueryClient>,
  taskId: number,
  userMsg: Pick<ReportChatMessage, 'content' | 'action_type' | 'target_step_id' | 'target_artifact_id' | 'selection_context'>
) {
  const key = ['chat-messages', taskId] as const
  const previous = qc.getQueryData<ReportChatMessage[]>(key)
  const nowIso = new Date().toISOString()
  const baseTempId = -Date.now()
  const optimisticUser: ReportChatMessage = {
    id: baseTempId,
    report_id: taskId,
    role: 'user',
    content: userMsg.content,
    action_type: userMsg.action_type,
    target_step_id: userMsg.target_step_id,
    target_artifact_id: userMsg.target_artifact_id,
    selection_context: userMsg.selection_context,
    status: 'completed',
    created_at: nowIso,
  }
  const optimisticAssistant: ReportChatMessage = {
    id: baseTempId - 1,
    report_id: taskId,
    role: 'assistant',
    content: '',
    action_type: userMsg.action_type || 'pending',
    target_step_id: userMsg.target_step_id,
    target_artifact_id: userMsg.target_artifact_id,
    selection_context: userMsg.selection_context,
    status: 'pending',
    created_at: nowIso,
  }
  qc.setQueryData<ReportChatMessage[]>(key, [...(previous || []), optimisticUser, optimisticAssistant])
  return { previous }
}

export function useInlineEdit() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({
      taskId,
      artifactId,
      selectedText,
      instruction,
      beforeContext,
      afterContext,
    }: {
      taskId: number
      artifactId: number
      selectedText: string
      instruction: string
      beforeContext?: string
      afterContext?: string
    }) => {
      const { data } = await apiClient.post<ApiResponse<ChatEditResponse>>(
        `/api/reports/${taskId}/inline-edit`,
        {
          artifact_id: artifactId,
          selected_text: selectedText,
          instruction,
          before_context: beforeContext || '',
          after_context: afterContext || '',
        }
      )
      return data.data
    },
    onMutate: async (vars) => {
      await qc.cancelQueries({ queryKey: ['chat-messages', vars.taskId] })
      return appendOptimisticChatPair(qc, vars.taskId, {
        content: `[划词改写] ${vars.instruction}`,
        action_type: 'inline_edit',
        target_artifact_id: vars.artifactId,
        selection_context: {
          selected_text: vars.selectedText,
          before_context: vars.beforeContext,
          after_context: vars.afterContext,
        },
      })
    },
    onError: (_err, vars, ctx) => {
      if (ctx?.previous !== undefined) {
        qc.setQueryData(['chat-messages', vars.taskId], ctx.previous)
      }
    },
    onSuccess: (_, vars) => {
      qc.invalidateQueries({ queryKey: ['chat-messages', vars.taskId] })
    },
  })
}

export function useExportReport() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (taskId: number) => {
      const { data } = await apiClient.post<
        ApiResponse<{ pdf_path?: string; docx_path?: string; pdf_url?: string; docx_url?: string }>
      >(`/api/reports/${taskId}/export`)
      return data.data
    },
    onSuccess: (_, taskId) => {
      qc.invalidateQueries({ queryKey: ['reports', 'detail', taskId] })
    },
  })
}

export function useChatEdit() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({
      taskId,
      message,
      targetStepId,
      targetArtifactId,
    }: {
      taskId: number
      message: string
      targetStepId?: string
      targetArtifactId?: number
    }) => {
      const { data } = await apiClient.post<ApiResponse<ChatEditResponse>>(
        `/api/reports/${taskId}/chat`,
        { message, target_step_id: targetStepId, target_artifact_id: targetArtifactId }
      )
      return data.data
    },
    onMutate: async (vars) => {
      await qc.cancelQueries({ queryKey: ['chat-messages', vars.taskId] })
      return appendOptimisticChatPair(qc, vars.taskId, {
        content: vars.message,
        target_step_id: vars.targetStepId,
        target_artifact_id: vars.targetArtifactId,
      })
    },
    onError: (_err, vars, ctx) => {
      if (ctx?.previous !== undefined) {
        qc.setQueryData(['chat-messages', vars.taskId], ctx.previous)
      }
    },
    onSuccess: (_, vars) => invalidateReport(qc, vars.taskId),
  })
}

export function useRerunStep() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ taskId, stepId }: { taskId: number; stepId: string }) => {
      const { data } = await apiClient.post<ApiResponse<ChatEditResponse>>(
        `/api/reports/${taskId}/rerun/${stepId}`
      )
      return data.data
    },
    onSuccess: (_, vars) => invalidateReport(qc, vars.taskId),
  })
}

export function useRestoreVersion() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({
      taskId,
      artifactId,
      versionId,
    }: {
      taskId: number
      artifactId: number
      versionId: number
    }) => {
      const { data } = await apiClient.post<ApiResponse<unknown>>(
        `/api/reports/${taskId}/artifacts/${artifactId}/restore`,
        { version_id: versionId }
      )
      return data.data
    },
    onSuccess: (_, vars) => {
      invalidateReport(qc, vars.taskId)
      qc.invalidateQueries({ queryKey: ['artifact-versions', vars.taskId, vars.artifactId] })
    },
  })
}

// ---- 认证 ----

export function useLogin() {
  return useMutation({
    mutationFn: async (payload: LoginRequest) => {
      const { data } = await apiClient.post<ApiResponse<{ user: User; access_token: string }>>(
        '/api/user/login',
        payload
      )
      return data.data
    },
  })
}

export function useRegister() {
  return useMutation({
    mutationFn: async (payload: RegisterRequest) => {
      const { data } = await apiClient.post<ApiResponse<{ id: number; username: string }>>(
        '/api/user/register',
        payload
      )
      return data.data
    },
  })
}

// ---- 设置 ----

export function useUpdateProfile() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (payload: { username: string; email: string }) => {
      const { data } = await apiClient.put<ApiResponse<unknown>>('/api/user/profile', payload)
      return data.data
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['userProfile'] }),
  })
}

export function useUpdatePassword() {
  return useMutation({
    mutationFn: async (payload: { old_password: string; new_password: string; confirm_password: string }) => {
      const { data } = await apiClient.put<ApiResponse<unknown>>('/api/user/password', payload)
      return data.data
    },
  })
}

// ---- 管理后台 ----

export function useAdminStopTask() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (taskId: number) => {
      const { data } = await apiClient.post<ApiResponse<null>>(`/api/admin/tasks/${taskId}/stop`)
      return data.data
    },
    onSuccess: (_, taskId) => {
      invalidateReportListsAndStats(qc)
      qc.invalidateQueries({ queryKey: ['reports', 'detail', taskId] })
      qc.invalidateQueries({ queryKey: ['report-status', taskId] })
    },
  })
}

export function useAdminDeleteTask() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (taskId: number) => {
      const { data } = await apiClient.delete<ApiResponse<null>>(`/api/admin/tasks/${taskId}`)
      return data.data
    },
    onSuccess: (_, taskId) => {
      qc.removeQueries({ queryKey: ['reports', 'detail', taskId] })
      invalidateReportListsAndStats(qc)
    },
  })
}

export function useAdminUpdateUserRole() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ userId, role }: { userId: number; role: string }) => {
      const { data } = await apiClient.put<ApiResponse<null>>(`/api/admin/users/${userId}/role?role=${role}`)
      return data.data
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['adminUsers'] }),
  })
}

export function useAdminDeleteUser() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (userId: number) => {
      const { data } = await apiClient.delete<ApiResponse<null>>(`/api/admin/users/${userId}`)
      return data.data
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['adminUsers'] })
      qc.invalidateQueries({ queryKey: ['adminStats'] })
    },
  })
}

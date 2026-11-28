import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from '@/lib/toast'
import { useAuthStore } from '@/stores/authStore'

const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'

interface StreamState {
  connected: boolean
  streamingStepId: string | null
  streamingArtifactText: string
  streamingChat: Record<number, string>
}

export function useReportStream(
  taskId: number | undefined,
  enabled: boolean,
  onConnectionChange?: (connected: boolean) => void
): StreamState {
  const qc = useQueryClient()
  const [connected, setConnected] = useState(false)
  const [streamingStepId, setStreamingStepId] = useState<string | null>(null)
  const [streamingArtifactText, setStreamingArtifactText] = useState('')
  const [streamingChat, setStreamingChat] = useState<Record<number, string>>({})

  const lastStepRef = useRef<string | null>(null)
  const artifactBufRef = useRef<{ stepId: string | null; reset: boolean; delta: string }>({
    stepId: null,
    reset: false,
    delta: '',
  })
  const chatBufRef = useRef<Record<number, string>>({})
  const flushRafRef = useRef<number | null>(null)

  useEffect(() => {
    if (!taskId || !enabled) {
      return
    }

    let cancelled = false
    let controller = new AbortController()
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null

    const flushDeltas = () => {
      flushRafRef.current = null
      if (cancelled) return

      const artBuf = artifactBufRef.current
      if (artBuf.reset || artBuf.delta) {
        const nextStep = artBuf.stepId
        const isReset = artBuf.reset
        const chunk = artBuf.delta
        artifactBufRef.current = { stepId: nextStep, reset: false, delta: '' }
        if (isReset) {
          setStreamingStepId(nextStep)
          setStreamingArtifactText(chunk)
        } else if (chunk) {
          setStreamingArtifactText((prev) => prev + chunk)
        }
      }

      const chatPending = chatBufRef.current
      const chatKeys = Object.keys(chatPending)
      if (chatKeys.length > 0) {
        chatBufRef.current = {}
        setStreamingChat((prev) => {
          const next = { ...prev }
          for (const k of chatKeys) {
            const mid = Number(k)
            next[mid] = (next[mid] || '') + chatPending[mid]
          }
          return next
        })
      }
    }

    const scheduleFlush = () => {
      if (flushRafRef.current === null) {
        flushRafRef.current = requestAnimationFrame(flushDeltas)
      }
    }

    const clearArtifactStream = () => {
      artifactBufRef.current = { stepId: null, reset: false, delta: '' }
      lastStepRef.current = null
      setStreamingArtifactText('')
      setStreamingStepId(null)
    }

    const updateConn = (val: boolean) => {
      setConnected(val)
      onConnectionChange?.(val)
    }

    const invalidateAll = () => {
      qc.invalidateQueries({ queryKey: ['reports'] })
      qc.invalidateQueries({ queryKey: ['report-status', taskId] })
      qc.invalidateQueries({ queryKey: ['report-pipeline', taskId] })
      qc.invalidateQueries({ queryKey: ['report-artifacts', taskId] })
      qc.invalidateQueries({ queryKey: ['tool-events', taskId] })
      qc.invalidateQueries({ queryKey: ['report-sources', taskId] })
    }

    const handleEvent = (eventType: string, rawData: string) => {
      if (!rawData) return
      let data: Record<string, unknown>
      try {
        data = JSON.parse(rawData)
      } catch {
        return
      }

      if (eventType === 'artifact.delta') {
        const stepId = typeof data.step_id === 'string' ? data.step_id : null
        const delta = typeof data.delta === 'string' ? data.delta : ''
        if (stepId && stepId !== lastStepRef.current) {
          lastStepRef.current = stepId
          artifactBufRef.current = { stepId, reset: true, delta }
        } else {
          artifactBufRef.current.delta += delta
        }
        scheduleFlush()
        return
      }

      if (eventType === 'chat.delta') {
        const messageId = Number(data.message_id)
        const delta = typeof data.delta === 'string' ? data.delta : ''
        if (messageId && delta) {
          chatBufRef.current[messageId] = (chatBufRef.current[messageId] || '') + delta
          scheduleFlush()
        }
        return
      }

      if (eventType === 'chat.completed') {
        const messageId = Number(data.message_id)
        if (messageId) {
          delete chatBufRef.current[messageId]
          setStreamingChat((prev) => {
            const copy = { ...prev }
            delete copy[messageId]
            return copy
          })
        }
        if (data.action_type === 'inline_edit') {
          if (data.status === 'completed') {
            const meta = data.result_meta as { new_version?: number } | undefined
            toast.success(`局部改写完成（v${meta?.new_version || '?'}）`)
          } else if (data.status === 'failed') {
            toast.error(typeof data.content === 'string' ? data.content : '局部改写失败')
          }
        }
        qc.invalidateQueries({ queryKey: ['chat-messages', taskId] })
        invalidateAll()
        return
      }

      if (eventType === 'artifact.updated') {
        clearArtifactStream()
        qc.invalidateQueries({ queryKey: ['report-artifacts', taskId] })
        qc.invalidateQueries({ queryKey: ['artifact-versions', taskId] })
        qc.invalidateQueries({ queryKey: ['reports', 'detail', taskId] })
        return
      }

      if (eventType === 'tool.event') {
        qc.invalidateQueries({ queryKey: ['tool-events', taskId] })
        return
      }

      if (
        eventType === 'step.started' ||
        eventType === 'step.completed' ||
        eventType === 'step.failed' ||
        eventType === 'step.cancelled' ||
        eventType === 'hitl.outline_ready' ||
        eventType === 'quality.scored' ||
        eventType === 'task.status'
      ) {
        if (eventType === 'step.completed' || eventType === 'step.cancelled' || eventType === 'task.status') {
          clearArtifactStream()
        }
        invalidateAll()
      }
    }

    const connect = async () => {
      controller = new AbortController()
      const token = localStorage.getItem('token')
      if (!token) return

      try {
        const resp = await fetch(`${API_BASE_URL}/api/reports/${taskId}/stream`, {
          method: 'GET',
          headers: {
            Authorization: `Bearer ${token}`,
            Accept: 'text/event-stream',
          },
          signal: controller.signal,
        })

        if (resp.status === 401) {
          useAuthStore.getState().logout()
          return
        }
        if (!resp.ok || !resp.body) {
          throw new Error(`SSE HTTP ${resp.status}`)
        }

        updateConn(true)
        const reader = resp.body.getReader()
        const decoder = new TextDecoder('utf-8')
        let buffer = ''
        let currentEvent = 'message'
        let dataLines: string[] = []

        while (!cancelled) {
          const { value, done } = await reader.read()
          if (done) break
          buffer += decoder.decode(value, { stream: true })
          const lines = buffer.split(/\r?\n/)
          buffer = lines.pop() ?? ''

          for (const line of lines) {
            if (line === '') {
              if (dataLines.length > 0) {
                handleEvent(currentEvent, dataLines.join('\n'))
              }
              currentEvent = 'message'
              dataLines = []
            } else if (line.startsWith(':')) {
              // keep-alive
            } else if (line.startsWith('event:')) {
              currentEvent = line.slice(6).trim()
            } else if (line.startsWith('data:')) {
              dataLines.push(line.slice(5).trimStart())
            }
          }
        }
      } catch {
        if (!cancelled) updateConn(false)
      }

      if (!cancelled) {
        updateConn(false)
        reconnectTimer = setTimeout(() => {
          if (!cancelled) {
            invalidateAll()
            void connect()
          }
        }, 2500)
      }
    }

    void connect()

    return () => {
      cancelled = true
      if (flushRafRef.current !== null) {
        cancelAnimationFrame(flushRafRef.current)
        flushRafRef.current = null
      }
      setConnected(false)
      onConnectionChange?.(false)
      controller.abort()
      if (reconnectTimer) clearTimeout(reconnectTimer)
    }
  }, [taskId, enabled, qc, onConnectionChange])

  return {
    connected: Boolean(taskId && enabled && connected),
    streamingStepId,
    streamingArtifactText,
    streamingChat,
  }
}

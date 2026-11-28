import { memo, useEffect, useRef, useState } from 'react'
import { Loader2 } from 'lucide-react'
import Send from 'reicon-react/icons/Send'
import Sparkles from 'reicon-react/icons/Sparkles'
import { IconFrame } from '@/components/ui/IconFrame'
import type { ChatEditResponse, ReportChatMessage } from '@/types'

const QUICK_HINTS = [
  '@润色 优化表达，增强专业观点感',
  '@资料 补充最新行业案例与引用',
  '精简全文摘要，控制在 250 字以内',
]

interface ChatComposerProps {
  messages: ReportChatMessage[]
  streamingChat: Record<number, string>
  disabled: boolean
  disabledHint?: string
  pending: boolean
  onSend: (message: string) => Promise<ChatEditResponse>
}

/** 持久化对话编辑区：展示 DB 对话历史 + 实时 SSE 流式气泡 */
export const ChatComposer = memo(function ChatComposer({
  messages,
  streamingChat,
  disabled,
  disabledHint,
  pending,
  onSend,
}: ChatComposerProps) {
  const [input, setInput] = useState('')
  const scrollRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [messages.length, streamingChat])

  const handleSend = async () => {
    const message = input.trim()
    if (!message || pending || disabled) return
    setInput('')
    await onSend(message)
  }

  return (
    <div className="flex min-h-0 flex-col border-t border-border bg-card">
      <div className="flex items-center justify-between border-b border-border/60 px-4 py-3">
        <span className="text-sm font-semibold text-foreground">共创对话</span>
        {!disabled && (
          <span className="text-xs text-muted-foreground">支持 @步骤名 或直接修改</span>
        )}
      </div>

      {messages.length > 0 && (
        <div ref={scrollRef} className="scrollbar-thin max-h-56 space-y-3 overflow-y-auto px-4 py-3">
          {messages.map((msg) => {
            const liveText = streamingChat[msg.id]
            const isUser = msg.role === 'user'
            const isPending = msg.status === 'pending' || msg.status === 'streaming'
            const display = liveText || msg.content

            return (
              <div key={msg.id} className={isUser ? 'flex justify-end' : 'flex justify-start'}>
                <div
                  className={
                    isUser
                      ? 'max-w-[88%] rounded-xl rounded-br-sm bg-primary px-3 py-2 text-sm leading-relaxed text-primary-foreground'
                      : `max-w-[92%] rounded-xl rounded-bl-sm px-3 py-2 text-sm leading-relaxed ${
                          msg.status === 'failed'
                            ? 'bg-destructive/10 text-destructive'
                            : 'bg-muted text-foreground'
                        }`
                  }
                >
                  {msg.selection_context?.selected_text && (
                    <div className="mb-1 border-l-2 border-primary-foreground/50 pl-2 text-xs opacity-85">
                      选中片段：{msg.selection_context.selected_text.slice(0, 60)}
                      {msg.selection_context.selected_text.length > 60 ? '...' : ''}
                    </div>
                  )}
                  {display ? (
                    <span className="whitespace-pre-wrap break-words">{display}</span>
                  ) : isPending ? (
                    <span className="inline-flex items-center gap-2 text-muted-foreground">
                      <IconFrame icon={Loader2} iconClassName="animate-spin" />
                      正在异步处理指令...
                    </span>
                  ) : null}
                </div>
              </div>
            )
          })}
        </div>
      )}

      {!disabled && messages.length === 0 && (
        <div className="flex flex-wrap gap-2 px-4 pt-3">
          {QUICK_HINTS.map((hint) => (
            <button
              key={hint}
              type="button"
              onClick={() => setInput(hint)}
              className="rounded-full border border-border bg-muted/40 px-3 py-1 text-xs text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
            >
              {hint}
            </button>
          ))}
        </div>
      )}

      <div className="p-4">
        {disabled && disabledHint && (
          <p className="mb-2 flex items-center gap-1 text-xs text-muted-foreground">
            <IconFrame icon={Sparkles} iconClassName="text-primary" />
            <span>{disabledHint}</span>
          </p>
        )}
        <div className="flex items-end gap-2 rounded-xl border border-input bg-background px-3 py-2 focus-within:border-primary">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={
              disabled ? '报告完成或暂停后可发送指令' : '输入修改指令，或 @大纲 / @资料 / @润色...'
            }
            rows={1}
            disabled={disabled}
            className="max-h-24 min-h-8 flex-1 resize-none border-0 bg-transparent py-1 text-sm text-foreground outline-none placeholder:text-muted-foreground disabled:cursor-not-allowed"
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                void handleSend()
              }
            }}
          />
          <button
            type="button"
            onClick={() => void handleSend()}
            disabled={disabled || !input.trim() || pending}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
            aria-label="发送"
          >
            <IconFrame
              icon={pending ? Loader2 : Send}
              iconClassName={pending ? 'animate-spin' : undefined}
            />
          </button>
        </div>
      </div>
    </div>
  )
})

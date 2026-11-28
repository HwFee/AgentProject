import { useState } from 'react'
import { Loader2 } from 'lucide-react'
import Sparkles from 'reicon-react/icons/Sparkles'
import X from 'reicon-react/icons/X'
import { IconFrame } from '@/components/ui/IconFrame'

const QUICK_ACTIONS = [
  { label: '精简', instruction: '将这段文字精简压缩，保留核心论点与数据，去除冗余修饰' },
  { label: '扩写', instruction: '结合上下文将这段内容扩写得更有深度与细节支撑' },
  { label: '更专业', instruction: '改写为更严谨、行业分析风格的表达，消除 AI 套话' },
  { label: '列要点', instruction: '将这段内容重构为结构清晰的 Markdown 要点列表' },
]

interface InlineEditPopoverProps {
  rect: { top: number; left: number }
  selectedText: string
  pending: boolean
  onSubmit: (instruction: string) => void
  onClose: () => void
}

/** 划词局部改写浮窗 */
export function InlineEditPopover({
  rect,
  selectedText,
  pending,
  onSubmit,
  onClose,
}: InlineEditPopoverProps) {
  const [customInput, setCustomInput] = useState('')

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!customInput.trim() || pending) return
    onSubmit(customInput.trim())
  }

  return (
    <div
      style={{ top: Math.max(8, rect.top), left: Math.max(12, rect.left) }}
      className="fixed z-50 w-80 max-w-[92vw] rounded-xl border border-border bg-popover p-3 text-popover-foreground"
      onMouseDown={(e) => e.stopPropagation()}
    >
      <div className="mb-2 flex items-center justify-between gap-2">
        <div className="flex items-center gap-1 text-xs font-medium text-primary">
          <IconFrame icon={Sparkles} />
          <span>局部改写（已选 {selectedText.length} 字）</span>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="flex h-6 w-6 items-center justify-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground"
          aria-label="关闭"
        >
          <IconFrame icon={X} />
        </button>
      </div>

      <div className="mb-2 flex flex-wrap gap-2">
        {QUICK_ACTIONS.map((item) => (
          <button
            key={item.label}
            type="button"
            disabled={pending}
            onClick={() => onSubmit(item.instruction)}
            className="h-7 rounded-lg border border-border bg-muted/50 px-2 text-xs font-medium text-foreground transition-colors hover:border-primary/40 hover:bg-accent disabled:opacity-50"
          >
            {item.label}
          </button>
        ))}
      </div>

      <form onSubmit={handleSubmit} className="flex items-center gap-2">
        <input
          type="text"
          value={customInput}
          onChange={(e) => setCustomInput(e.target.value)}
          disabled={pending}
          placeholder="输入自定义修改指令，回车执行..."
          className="h-8 flex-1 rounded-lg border border-input bg-card px-3 text-xs text-foreground outline-none placeholder:text-muted-foreground focus:border-primary"
        />
        <button
          type="submit"
          disabled={pending || !customInput.trim()}
          className="inline-flex h-8 items-center justify-center rounded-lg bg-primary px-3 text-xs font-medium text-primary-foreground disabled:opacity-50"
        >
          {pending ? <Loader2 className="h-4 w-4 animate-spin" /> : '改写'}
        </button>
      </form>
    </div>
  )
}

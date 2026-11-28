import { useState } from 'react'
import { Loader2, Save } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { IconFrame } from '@/components/ui/IconFrame'

interface CanvasEditorProps {
  initialContent: string
  saving: boolean
  onSave: (content: string, changeReason: string) => Promise<void>
}

export function CanvasEditor({ initialContent, saving, onSave }: CanvasEditorProps) {
  const [content, setContent] = useState(initialContent)
  const [reason, setReason] = useState('')

  const dirty = content !== initialContent

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-muted/20 px-6 py-3">
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <span>{content.length} 字符</span>
          {dirty && <span className="rounded-lg bg-warning/15 px-2 py-1 text-warning">有未保存修改</span>}
        </div>
        <div className="flex items-center gap-2">
          <input
            type="text"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="变更说明（可选）"
            className="h-8 w-44 rounded-lg border border-input bg-card px-3 text-xs text-foreground outline-none focus:border-primary"
          />
          <Button
            size="sm"
            disabled={!dirty || saving}
            onClick={() => onSave(content, reason.trim() || '用户手动编辑')}
            className="gap-1"
          >
            <IconFrame
              icon={saving ? Loader2 : Save}
              iconClassName={saving ? 'animate-spin' : undefined}
            />
            <span>保存为新版本</span>
          </Button>
        </div>
      </div>

      <textarea
        value={content}
        onChange={(e) => setContent(e.target.value)}
        className="scrollbar-thin flex-1 resize-none bg-card p-6 font-mono text-sm leading-relaxed text-card-foreground outline-none"
        placeholder="在此直接编辑 Markdown 内容..."
      />
    </div>
  )
}

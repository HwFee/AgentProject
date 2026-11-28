import { memo, useEffect, useId, useState } from 'react'
import { useUIStore } from '@/stores/uiStore'

interface MermaidBlockProps {
  code: string
}

/** 在 Canvas 中按需动态加载并安全渲染 Mermaid 流程图/架构图 */
export const MermaidBlock = memo(function MermaidBlock({ code }: MermaidBlockProps) {
  const theme = useUIStore((s) => s.theme)
  const rawId = useId().replace(/[:]/g, '')
  const [renderResult, setRenderResult] = useState<{
    key: string
    svg: string
    failed: boolean
  }>({ key: '', svg: '', failed: false })

  const currentKey = `${theme}:${code}`

  useEffect(() => {
    let active = true
    void (async () => {
      try {
        const { default: mermaid } = await import('mermaid')
        if (!active) return
        mermaid.initialize({
          startOnLoad: false,
          theme: theme === 'dark' ? 'dark' : 'neutral',
          securityLevel: 'strict',
        })
        const res = await mermaid.render(`mmd_${rawId}`, code.trim())
        if (active) setRenderResult({ key: currentKey, svg: res.svg, failed: false })
      } catch {
        if (active) setRenderResult({ key: currentKey, svg: '', failed: true })
      }
    })()

    return () => {
      active = false
    }
  }, [code, currentKey, rawId, theme])

  const svg = renderResult.key === currentKey ? renderResult.svg : ''
  const failed = renderResult.key === currentKey ? renderResult.failed : false

  if (failed || !svg) {
    return (
      <pre className="overflow-x-auto rounded-lg border border-border bg-muted/60 p-3 text-xs text-muted-foreground">
        <code>{code}</code>
      </pre>
    )
  }

  return (
    <div
      className="my-4 flex justify-center overflow-x-auto rounded-xl border border-border bg-card p-4"
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  )
})

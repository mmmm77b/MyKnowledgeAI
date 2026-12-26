import { useState } from 'react'
import { Bot, ChevronDown, Play } from 'lucide-react'
import { apiSend } from '../api/client'
import { Badge, Button, EmptyState, MarkdownContent } from '../components/ui'

interface AgentStep {
  type?: string
  tool?: string
  input?: string
  observation?: string
  role_label?: string
  role?: string
  task?: string
  answer?: string
  thought?: string
  [key: string]: unknown
}
interface AgentResult {
  answer?: string
  steps?: AgentStep[]
  role_label?: string
  approval_required?: boolean
  pending_approval_id?: number | string
  [key: string]: unknown
}

const ROLES = [
  ['auto', '角色：自动选择'], ['general', '通用助手'], ['tutor', '学习导师'],
  ['researcher', '技术研究'], ['coder', '编程开发'], ['knowledge', '知识管理'], ['web_reader', '网页阅读'],
]

export function AgentPage() {
  const [question, setQuestion] = useState('')
  const [role, setRole] = useState('auto')
  const [withPlan, setWithPlan] = useState(false)
  const [collaborate, setCollaborate] = useState(false)
  const [parallel, setParallel] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<AgentResult | null>(null)

  async function run() {
    const q = question.trim()
    if (!q || busy) return
    setBusy(true)
    setError('')
    setResult(null)
    try {
      const data = await apiSend<AgentResult>('/agent', 'POST', {
        question: q,
        role,
        with_plan: withPlan,
        collaborate,
        collab_parallel: collaborate && parallel,
      })
      setResult(data)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex h-16 shrink-0 items-center justify-between border-b border-line bg-surface px-6">
        <div>
          <div className="text-[11px] font-medium uppercase tracking-[0.16em] text-muted">工作台 / Agent</div>
          <h1 className="text-[17px] font-semibold tracking-tight">ReAct Agent</h1>
        </div>
        <a href="../agent.html" className="text-[11px] text-muted hover:text-accent">旧版完整界面 ↗</a>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-4xl px-6 py-6">
          <section className="rounded-2xl border border-line bg-surface p-4">
            <div className="flex items-center gap-2 text-sm font-semibold"><Bot className="h-4 w-4 text-accent" />让 Agent 用工具处理一个任务</div>
            <textarea
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              rows={3}
              placeholder="例如：知识库里讲了什么 RAG 相关内容？帮我对比几个方案。"
              className="mt-3 w-full resize-none rounded-xl border border-line bg-canvas/50 px-3 py-2.5 text-sm outline-none placeholder:text-muted/70 focus:border-accent/40 focus:ring-2 focus:ring-accent/10"
            />
            <div className="mt-3 flex flex-wrap items-center gap-3">
              <select value={role} onChange={(e) => setRole(e.target.value)} className="h-8 rounded-lg border border-line bg-surface px-2.5 text-xs">
                {ROLES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
              <label className="flex items-center gap-1.5 text-[11.5px] text-muted"><input type="checkbox" checked={withPlan} onChange={(e) => setWithPlan(e.target.checked)} />先规划再执行</label>
              <label className="flex items-center gap-1.5 text-[11.5px] text-muted"><input type="checkbox" checked={collaborate} onChange={(e) => setCollaborate(e.target.checked)} />多 Agent 协作</label>
              <label className={collaborate ? 'flex items-center gap-1.5 text-[11.5px] text-muted' : 'flex items-center gap-1.5 text-[11.5px] text-muted/40'}><input type="checkbox" disabled={!collaborate} checked={parallel} onChange={(e) => setParallel(e.target.checked)} />并行执行</label>
              <Button className="ml-auto" onClick={() => void run()} disabled={busy || !question.trim()}>
                <Play className="h-3.5 w-3.5" />{busy ? '运行中…' : '运行'}
              </Button>
            </div>
            {error && <div className="mt-3 rounded-lg bg-danger-soft px-3 py-2 text-xs text-danger">{error}</div>}
          </section>

          {!result && !busy && (
            <EmptyState icon={Bot} title="还没有运行结果" description="可以选择角色、先规划或多 Agent 协作；内部多步推理可能需要十几秒。" />
          )}

          {result && (
            <div className="mt-5 space-y-4">
              {result.role_label && <div className="text-xs text-muted">本次角色：<span className="font-medium text-ink">{result.role_label}</span></div>}
              {(result.approval_required || result.pending_approval_id) && (
                <div className="rounded-xl border border-warning/30 bg-warning-soft p-3 text-sm text-warning">
                  这次运行需要工具审批，请到 <a className="underline" href="../agent.html">旧版 Agent 页面</a> 处理确认。
                </div>
              )}
              {result.answer && (
                <section className="rounded-2xl border border-line bg-surface px-5 py-4">
                  <div className="mb-2 text-xs font-semibold text-muted">答案</div>
                  <MarkdownContent>{result.answer}</MarkdownContent>
                </section>
              )}
              {result.steps && result.steps.length > 0 && (
                <section>
                  <div className="mb-2 text-xs font-semibold text-muted">执行轨迹（{result.steps.length} 步）</div>
                  <div className="space-y-2">
                    {result.steps.map((step, index) => <StepCard key={index} step={step} index={index} />)}
                  </div>
                </section>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

function StepCard({ step, index }: { step: AgentStep; index: number }) {
  const label = step.type === 'tool' ? `工具 · ${step.tool ?? ''}`
    : step.type === 'delegate' ? `子 Agent · ${step.role_label ?? step.role ?? ''}`
      : step.type === 'approval_required' ? `需要确认 · ${step.tool ?? ''}`
        : step.type || 'step'
  const brief = step.thought || step.task || step.input || ''
  return (
    <details className="group rounded-xl border border-line bg-surface px-3.5 py-2.5" open={index === 0}>
      <summary className="flex cursor-pointer list-none items-center gap-2">
        <ChevronDown className="h-3.5 w-3.5 text-muted transition-transform group-open:rotate-180" />
        <Badge variant="neutral">#{index + 1}</Badge>
        <span className="text-[12px] font-medium text-ink">{label}</span>
        {brief && <span className="min-w-0 flex-1 truncate text-[11px] text-muted">{brief}</span>}
      </summary>
      <pre className="mt-3 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-canvas p-3 text-[11.5px] leading-5 text-muted">
        {JSON.stringify(step, null, 2)}
      </pre>
    </details>
  )
}

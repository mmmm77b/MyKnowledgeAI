import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bot, Play } from 'lucide-react'
import { apiGet, apiSend, fetchSpaces } from '../api/client'
import { Badge, Button, EmptyState, MarkdownContent, Spinner, Textarea } from '../components/ui'
import { Dialog } from '../components/Dialog'
import { ApprovalsPanel } from './agent/ApprovalsPanel'
import { RunHistory } from './agent/RunHistory'
import { StepCard } from './agent/StepCard'
import {
  ROLE_LABELS,
  runStatusLabel,
  type AgentResult,
  type AgentRun,
  type AgentRunDetail,
} from './agent/types'

const ROLE_OPTIONS: Array<[string, string]> = [
  ['auto', '角色：自动选择'],
  ...Object.entries(ROLE_LABELS).filter(([value]) => value !== 'multi'),
]

export function AgentPage() {
  const qc = useQueryClient()
  const [question, setQuestion] = useState('')
  const [role, setRole] = useState('auto')
  const [spaceId, setSpaceId] = useState('all')
  const [withPlan, setWithPlan] = useState(false)
  const [collaborate, setCollaborate] = useState(false)
  const [parallel, setParallel] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<AgentResult | null>(null)
  const [decisionMsg, setDecisionMsg] = useState('')
  const [continueRun, setContinueRun] = useState<AgentRun | null>(null)
  const [continueQuestion, setContinueQuestion] = useState('')
  const [continueBusy, setContinueBusy] = useState(false)
  const [continueError, setContinueError] = useState('')

  const spacesQuery = useQuery({ queryKey: ['spaces'], queryFn: fetchSpaces, staleTime: 30_000 })
  const spaces = (spacesQuery.data?.spaces ?? []).filter((space) => !space.archived)
  const selectedSpace = spaceId === 'all' ? null : Number(spaceId)

  async function refreshAgentQueries() {
    await qc.invalidateQueries({ queryKey: ['agent-approvals'] })
    await qc.invalidateQueries({ queryKey: ['agent-runs'] })
    await qc.invalidateQueries({ queryKey: ['agent-stats'] })
  }

  async function run() {
    const q = question.trim()
    if (!q || busy) return
    setBusy(true)
    setError('')
    setDecisionMsg('')
    setResult(null)
    try {
      const data = await apiSend<AgentResult>('/agent', 'POST', {
        question: q,
        role,
        with_plan: withPlan,
        collaborate,
        collab_parallel: collaborate && parallel,
        space_id: selectedSpace,
      })
      setResult(data)
      await refreshAgentQueries()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  function handleDecided(data: AgentResult, approved: boolean) {
    setResult(data)
    setError('')
    setDecisionMsg(approved ? '已允许工具调用，Agent 已继续执行。' : '已拒绝该工具调用。')
  }

  async function openRun(runId: number) {
    setError('')
    setDecisionMsg('')
    try {
      const detail = await apiGet<AgentRunDetail>(`/agent/runs/${runId}`)
      setResult({
        answer: detail.answer,
        steps: detail.steps ?? [],
        role_label: detail.agent_role,
        run_id: detail.id,
        status: detail.status,
        error: detail.error,
        question: detail.question,
      })
    } catch (e) {
      setError((e as Error).message)
    }
  }

  function startContinue(run: AgentRun) {
    setContinueRun(run)
    setContinueQuestion('')
    setContinueError('')
  }

  async function submitContinue() {
    if (!continueRun || continueBusy) return
    setContinueBusy(true)
    setContinueError('')
    try {
      const data = await apiSend<AgentResult>(`/agent/runs/${continueRun.id}/continue`, 'POST', {
        question: continueQuestion.trim(),
        max_steps: 5,
        with_plan: withPlan,
        role,
        collaborate,
        collab_parallel: collaborate && parallel,
        space_id: selectedSpace,
      })
      setResult(data)
      setDecisionMsg(`已从运行 #${continueRun.id} 继续执行。`)
      setContinueRun(null)
      setContinueQuestion('')
      await refreshAgentQueries()
    } catch (e) {
      setContinueError((e as Error).message)
    } finally {
      setContinueBusy(false)
    }
  }

  const pendingApproval = Boolean(result?.approval_required || result?.pending_approval_id || result?.approval_id || result?.status === 'pending_approval')
  const resultStatus = result?.status ? runStatusLabel(result.status) : null

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex min-h-16 shrink-0 items-center justify-between gap-4 border-b border-line bg-surface px-6 py-3">
        <div>
          <h1 className="text-[21px] font-semibold tracking-tight text-ink">ReAct Agent</h1>
          <div className="mt-0.5 text-xs text-muted">工具调用、多步执行与审批；运行记录保存在本机</div>
        </div>
        <a href="../agent.html" className="text-[11px] text-muted hover:text-accent">旧版完整界面 ↗</a>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto grid max-w-6xl gap-5 px-6 py-6 lg:grid-cols-[minmax(0,1.15fr)_minmax(340px,0.85fr)]">
          <div className="min-w-0 space-y-4">
            <section className="rounded-2xl border border-line bg-surface p-4">
              <div className="flex items-center gap-2 text-sm font-semibold text-ink"><Bot className="h-4 w-4 text-accent" />让 Agent 用工具处理一个任务</div>
              <Textarea
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={(e) => {
                  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                    e.preventDefault()
                    void run()
                  }
                }}
                rows={3}
                placeholder="例如：知识库里讲了什么 RAG 相关内容？帮我对比几个方案。"
                className="mt-3 resize-none rounded-xl bg-canvas/50"
              />
              <div className="mt-3 flex flex-wrap items-center gap-3">
                <select value={role} onChange={(e) => setRole(e.target.value)} aria-label="Agent 角色" className="h-8 rounded-lg border border-line bg-surface px-2.5 text-xs">
                  {ROLE_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
                <select value={spaceId} onChange={(e) => setSpaceId(e.target.value)} aria-label="检索知识空间" className="h-8 max-w-44 rounded-lg border border-line bg-surface px-2.5 text-xs">
                  <option value="all">检索范围：全部知识</option>
                  <option value="0">未分组</option>
                  {spaces.map((space) => <option key={space.id} value={space.id}>{space.name}</option>)}
                </select>
                <label className="flex items-center gap-1.5 text-xs text-muted"><input type="checkbox" checked={withPlan} onChange={(e) => setWithPlan(e.target.checked)} />先规划再执行</label>
                <label className="flex items-center gap-1.5 text-xs text-muted"><input type="checkbox" checked={collaborate} onChange={(e) => setCollaborate(e.target.checked)} />多 Agent 协作</label>
                <label className={collaborate ? 'flex items-center gap-1.5 text-xs text-muted' : 'flex items-center gap-1.5 text-xs text-muted/40'}><input type="checkbox" disabled={!collaborate} checked={parallel} onChange={(e) => setParallel(e.target.checked)} />并行执行</label>
                <Button className="ml-auto" onClick={() => void run()} disabled={busy || !question.trim()}>
                  {busy ? <Spinner /> : <Play className="h-3.5 w-3.5" />}{busy ? '运行中…' : '运行'}
                </Button>
              </div>
              <div className="mt-2 text-[11px] text-muted">Ctrl / ⌘ + Enter 运行；内部多步推理可能需要十几秒。</div>
              {error && <div role="alert" className="mt-3 rounded-lg bg-danger-soft px-3 py-2 text-xs text-danger">{error}</div>}
            </section>

            {decisionMsg && <div role="status" className="rounded-lg bg-accent-soft px-3 py-2 text-xs text-accent">{decisionMsg}</div>}

            {!result && !busy && (
              <EmptyState icon={Bot} title="还没有运行结果" description="选择角色、检索范围或协作模式后运行；审批与运行历史在右侧。" />
            )}

            {result && (
              <div className="space-y-4">
                <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
                  {result.role_label && <span>本次角色：<span className="font-medium text-ink">{ROLE_LABELS[result.role_label] || result.role_label}</span></span>}
                  {result.run_id && <span>运行 #{result.run_id}</span>}
                  {resultStatus && <Badge variant={resultStatus.variant}>{resultStatus.label}</Badge>}
                </div>
                {result.question && (
                  <div className="rounded-xl border border-line bg-surface px-4 py-3 text-xs leading-5 text-muted">
                    任务：<span className="text-ink">{result.question}</span>
                  </div>
                )}
                {pendingApproval && (
                  <div className="rounded-xl border border-warning/30 bg-warning-soft p-3 text-sm leading-6 text-warning">
                    这次运行需要工具审批。请在右侧「待确认工具调用」中查看参数并允许或拒绝。
                  </div>
                )}
                {result.error && <div role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-4 py-3 text-xs leading-5 text-danger">{result.error}</div>}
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

          <aside className="min-w-0 space-y-4">
            <ApprovalsPanel onDecided={handleDecided} />
            <RunHistory onOpen={(runId) => void openRun(runId)} onContinue={startContinue} />
          </aside>
        </div>
      </div>

      <Dialog
        open={continueRun !== null}
        onClose={continueBusy ? () => undefined : () => setContinueRun(null)}
        title="继续执行这条运行"
        description={continueRun ? `基于运行 #${continueRun.id} 的任务、步骤与结论继续。` : undefined}
        maxWidth="max-w-lg"
        footer={
          <>
            <Button variant="outline" size="sm" disabled={continueBusy} onClick={() => setContinueRun(null)}>取消</Button>
            <Button size="sm" disabled={continueBusy} onClick={() => void submitContinue()}>
              {continueBusy ? '执行中…' : '继续执行'}
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          {continueRun && <div className="rounded-lg bg-canvas/60 px-3 py-2 text-xs leading-5 text-muted">上一轮任务：<span className="text-ink">{continueRun.question}</span></div>}
          <div>
            <div className="mb-1 text-xs font-medium text-muted">补充要求（可选）</div>
            <Textarea
              data-autofocus
              value={continueQuestion}
              onChange={(e) => setContinueQuestion(e.target.value)}
              rows={4}
              placeholder="例如：请只补充刚才缺失的部分，并给出最终答案。"
              disabled={continueBusy}
            />
          </div>
          {continueError && <div role="alert" className="rounded-lg bg-danger-soft px-3 py-2 text-xs leading-5 text-danger">{continueError}</div>}
        </div>
      </Dialog>
    </div>
  )
}

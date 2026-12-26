import { ChevronDown } from 'lucide-react'
import { Badge } from '../../components/ui'
import type { AgentStep } from './types'

function text(value: unknown): string {
  if (value === null || value === undefined) return ''
  return typeof value === 'string' ? value : JSON.stringify(value, null, 2)
}

function stepLabel(step: AgentStep): string {
  if (step.type === 'tool') return `工具 · ${step.tool ?? '未知工具'}`
  if (step.type === 'delegate') return `子 Agent · ${step.role_label ?? step.role ?? '子任务'}`
  if (step.type === 'approval_required') return `需要确认 · ${step.tool ?? ''}`
  if (step.type === 'plan') return '任务规划'
  if (step.type === 'synthesis') return '汇总'
  if (step.type === 'thought') return '思考'
  return step.type || '执行步骤'
}

const FIELD_LABELS: Record<string, string> = {
  thought: '思考',
  task: '任务',
  tool: '工具',
  input: '输入',
  observation: '观察',
  answer: '回答',
  role_label: '角色',
  role: '角色标识',
}

export function StepCard({ step, index }: { step: AgentStep; index: number }) {
  const brief = text(step.thought || step.task || step.input || step.observation || step.answer).slice(0, 120)
  const fields = Object.entries(step).filter(([key, value]) => key !== 'type' && value !== undefined && value !== null && value !== '')
  return (
    <details className="group rounded-xl border border-line bg-surface px-3.5 py-2.5" open={index === 0}>
      <summary className="flex cursor-pointer list-none items-center gap-2">
        <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted transition-transform group-open:rotate-180" />
        <Badge variant="neutral">#{index + 1}</Badge>
        <span className="shrink-0 text-xs font-medium text-ink">{stepLabel(step)}</span>
        {brief && <span className="min-w-0 flex-1 truncate text-[11px] text-muted">{brief}</span>}
      </summary>
      <div className="mt-3 space-y-2.5 border-t border-line pt-3">
        {fields.length === 0 && <div className="text-xs text-muted">这一步没有更多细节。</div>}
        {fields.map(([key, value]) => (
          <div key={key}>
            <div className="mb-0.5 text-[11px] font-medium text-muted">{FIELD_LABELS[key] || key}</div>
            <div className="whitespace-pre-wrap break-words rounded-lg bg-canvas px-3 py-2 text-xs leading-5 text-ink/85">
              {text(value)}
            </div>
          </div>
        ))}
      </div>
    </details>
  )
}

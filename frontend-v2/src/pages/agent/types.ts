export interface AgentStep {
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

export interface AgentResult {
  answer?: string
  steps?: AgentStep[]
  role_label?: string
  approval_required?: boolean
  pending_approval_id?: number | string
  approval_id?: number | string
  run_id?: number
  status?: string
  error?: string
  question?: string
  [key: string]: unknown
}

export interface AgentRun {
  id: number
  question: string
  answer?: string
  status?: string
  error?: string
  max_steps?: number
  elapsed_ms?: number | null
  agent_role?: string
  step_count?: number
  created_at?: string
}

export interface AgentRunDetail extends AgentRun {
  steps?: AgentStep[]
}

export interface AgentApproval {
  id: number
  tool: string
  args: Record<string, unknown>
  preview?: string
  session_id?: number
  status: string
  created_at?: string
  decided_at?: string | null
}

export interface AgentStats {
  total: number
  ok: number
  failed: number
  success_rate: number
  avg_elapsed_ms?: number | null
  avg_steps?: number | null
}

export const ROLE_LABELS: Record<string, string> = {
  general: '通用助手',
  tutor: '学习导师',
  researcher: '技术研究',
  coder: '编程开发',
  knowledge: '知识管理',
  web_reader: '网页阅读',
  multi: '多 Agent 协作',
}

export function runStatusLabel(status?: string): { label: string; variant: 'success' | 'danger' | 'warning' | 'accent' | 'neutral' } {
  switch (status) {
    case 'ok': return { label: '成功', variant: 'success' }
    case 'error': return { label: '失败', variant: 'danger' }
    case 'max_steps': return { label: '步数用尽', variant: 'warning' }
    case 'pending_approval': return { label: '待审批', variant: 'accent' }
    default: return { label: status || '未知', variant: 'neutral' }
  }
}

export function formatDuration(ms?: number | null): string {
  if (ms === null || ms === undefined) return '—'
  if (ms < 1000) return `${ms}ms`
  return `${(ms / 1000).toFixed(1)}s`
}

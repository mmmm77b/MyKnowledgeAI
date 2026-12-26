export type StatusVariant = 'success' | 'warning' | 'neutral'

export const STATUS_META: Record<string, { label: string; variant: StatusVariant }> = {
  active: { label: '已收录', variant: 'success' },
  pending: { label: '待分类', variant: 'warning' },
  skipped: { label: '已跳过', variant: 'neutral' },
}

export function statusMeta(status?: string): { label: string; variant: StatusVariant } {
  return STATUS_META[status || 'pending'] ?? { label: status || '未知', variant: 'neutral' }
}

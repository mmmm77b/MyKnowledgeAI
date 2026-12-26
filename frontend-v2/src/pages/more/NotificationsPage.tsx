import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bell, CheckCheck, Trash2 } from 'lucide-react'
import { apiGet, apiSend } from '../../api/client'
import { Button, EmptyState, Skeleton } from '../../components/ui'

interface NotificationItem { id: number; text: string; read: number | boolean; created_at?: string }

export function NotificationsPage() {
  const qc = useQueryClient()
  const query = useQuery({ queryKey: ['notifications'], queryFn: () => apiGet<{ notifications: NotificationItem[] }>('/notifications') })
  async function reload() { await qc.invalidateQueries({ queryKey: ['notifications'] }); await qc.invalidateQueries({ queryKey: ['notifications-unread'] }) }
  async function markRead(id: number) { await apiSend(`/notifications/${id}/read`, 'POST'); await reload() }
  async function readAll() { await apiSend('/notifications/read-all', 'POST'); await reload() }
  async function remove(id: number) { await apiSend(`/notifications/${id}`, 'DELETE'); await reload() }
  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex h-16 shrink-0 items-center justify-between border-b border-line bg-surface px-6">
        <div><div className="text-[11px] font-medium uppercase tracking-[0.16em] text-muted">工作台 / 通知</div><h1 className="text-[17px] font-semibold tracking-tight">通知中心</h1></div>
        <Button variant="outline" size="sm" onClick={() => void readAll()}><CheckCheck className="h-3.5 w-3.5" />全部已读</Button>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        <div className="mx-auto max-w-3xl space-y-2">
          {query.isLoading && <div className="space-y-2"><Skeleton className="h-16 w-full" /><Skeleton className="h-16 w-full" /></div>}
          {query.data?.notifications.map((n) => (
            <div key={n.id} className={`rounded-xl border p-3.5 ${n.read ? 'border-line bg-surface' : 'border-accent/25 bg-accent-soft/50'}`}>
              <div className="flex items-start gap-2">
                <Bell className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${n.read ? 'text-muted' : 'text-accent'}`} />
                <div className="min-w-0 flex-1">
                  <div className="whitespace-pre-wrap text-[12.5px] leading-5 text-ink">{n.text}</div>
                  <div className="mt-1 text-[10.5px] text-muted">{n.created_at?.slice(0, 19).replace('T', ' ') || ''}</div>
                </div>
                <div className="flex shrink-0 gap-1">
                  {!n.read && <Button variant="ghost" size="sm" onClick={() => void markRead(n.id)}>已读</Button>}
                  <Button variant="ghost" size="icon" onClick={() => void remove(n.id)} title="删除"><Trash2 className="h-3.5 w-3.5" /></Button>
                </div>
              </div>
            </div>
          ))}
          {!query.isLoading && query.data?.notifications.length === 0 && <EmptyState icon={Bell} title="没有通知" />}
        </div>
      </div>
    </div>
  )
}

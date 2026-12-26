import { BookOpenText, ExternalLink, LogOut, Sparkles } from 'lucide-react'
import { NavLink, Outlet } from 'react-router-dom'
import { NAV_ITEMS } from './nav'
import { cn } from '../lib/utils'
import { useAuth } from '../auth/AuthProvider'

export function AppShell() {
  const { phase, user, logout } = useAuth()

  return (
    <div className="flex h-screen overflow-hidden bg-canvas text-ink">
      <aside className="flex w-[218px] shrink-0 flex-col border-r border-line bg-surface">
        <div className="flex h-16 items-center gap-2.5 border-b border-line px-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-ink text-white">
            <BookOpenText className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <div className="truncate text-sm font-semibold tracking-tight">MyKnowledgeAI</div>
            <div className="text-[11px] text-muted">个人知识中枢</div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto p-2.5">
          <div className="px-2 pb-1.5 pt-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-muted/70">
            工作台
          </div>
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon
            return (
              <NavLink
                key={item.path}
                to={item.path}
                className={({ isActive }) =>
                  cn(
                    'group flex items-start gap-2.5 rounded-lg px-2.5 py-2 transition-colors',
                    isActive
                      ? 'bg-accent-soft text-accent'
                      : 'text-muted hover:bg-muted-bg hover:text-ink',
                  )
                }
              >
                {({ isActive }) => (
                  <>
                    <Icon className={cn('mt-0.5 h-4 w-4 shrink-0', isActive ? 'text-accent' : 'text-muted/80')} />
                    <span className="min-w-0">
                      <span className="block text-[13px] font-medium leading-5">{item.label}</span>
                      <span className="block truncate text-[11px] leading-4 opacity-70">{item.hint}</span>
                    </span>
                  </>
                )}
              </NavLink>
            )
          })}
        </nav>

        <div className="space-y-2 border-t border-line p-3">
          {phase === 'authenticated' && user ? (
            <div className="flex items-center justify-between gap-2 rounded-lg bg-muted-bg px-2.5 py-2 text-[11px] text-muted">
              <span className="min-w-0 truncate">
                <span className="font-medium text-ink">{user.username}</span>
                {user.is_admin ? ' · 管理员' : ''}
              </span>
              <button
                type="button"
                onClick={() => void logout()}
                title="退出登录"
                aria-label="退出登录"
                className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-muted transition-colors hover:bg-surface hover:text-ink"
              >
                <LogOut className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : (
            <div className="flex items-center gap-2 rounded-lg bg-muted-bg px-2.5 py-2 text-[11px] text-muted">
              <span className="h-1.5 w-1.5 rounded-full bg-success" />
              本地工作台 · 数据在本机
            </div>
          )}
          <a
            href="../library.html"
            className="flex items-center justify-between rounded-lg px-2.5 py-1.5 text-[11px] text-muted transition-colors hover:bg-muted-bg hover:text-ink"
          >
            <span className="inline-flex items-center gap-1.5"><Sparkles className="h-3.5 w-3.5" />旧版入口</span>
            <ExternalLink className="h-3 w-3" />
          </a>
        </div>
      </aside>

      <main className="min-w-0 flex-1 overflow-hidden">
        <Outlet />
      </main>
    </div>
  )
}

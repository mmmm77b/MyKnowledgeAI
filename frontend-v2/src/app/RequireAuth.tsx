import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../auth/AuthProvider'
import { ErrorState, Spinner } from '../components/ui'

export function RequireAuth() {
  const { phase, error, reload } = useAuth()
  const location = useLocation()

  if (phase === 'loading') {
    return (
      <div className="flex h-screen items-center justify-center bg-canvas text-muted">
        <div className="flex items-center gap-2 text-sm">
          <Spinner />
          正在检查登录状态…
        </div>
      </div>
    )
  }

  if (phase === 'error') {
    return (
      <div className="flex h-screen items-center justify-center bg-canvas">
        <ErrorState
          title="无法连接 MyKnowledgeAI 后端"
          description={error || '请确认后端已启动，然后重试。'}
          onRetry={() => void reload()}
        />
      </div>
    )
  }

  if (phase === 'unauthenticated') {
    const from = `${location.pathname}${location.search}`
    return <Navigate to="/login" replace state={{ from }} />
  }

  return <Outlet />
}

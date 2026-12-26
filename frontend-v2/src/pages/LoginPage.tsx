import { useEffect, useState, type FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { ArrowRight, BookOpenText, ShieldCheck } from 'lucide-react'
import { useAuth } from '../auth/AuthProvider'
import { Button, Field, Input, PasswordInput, Spinner } from '../components/ui'
import { cn } from '../lib/utils'

type Mode = 'login' | 'register'

function safeFrom(value: unknown): string {
  if (typeof value !== 'string' || !value.startsWith('/') || value.startsWith('//')) return '/knowledge'
  return value
}

export function LoginPage() {
  const { phase, error: authError, login, register, reload } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const from = safeFrom((location.state as { from?: unknown } | null)?.from)
  const [mode, setMode] = useState<Mode>('login')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (phase === 'authenticated' || phase === 'disabled') navigate(from, { replace: true })
  }, [phase, from, navigate])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const name = username.trim()
    if (!name || !password) {
      setError('请输入用户名和密码')
      return
    }
    setBusy(true)
    setError('')
    try {
      if (mode === 'login') await login(name, password)
      else await register(name, password)
    } catch (e) {
      setError((mode === 'login' ? '登录失败：' : '注册失败：') + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  function switchMode(next: Mode) {
    setMode(next)
    setError('')
  }

  if (phase === 'loading') {
    return (
      <div className="flex h-screen items-center justify-center bg-canvas text-sm text-muted">
        <div className="flex items-center gap-2"><Spinner />正在检查登录状态…</div>
      </div>
    )
  }

  if (phase === 'error') {
    return (
      <div className="flex h-screen items-center justify-center bg-canvas p-6">
        <div className="w-full max-w-md rounded-2xl border border-line bg-surface p-6 text-center">
          <div className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-xl bg-danger-soft text-danger">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <h1 className="text-base font-semibold text-ink">无法连接后端</h1>
          <p className="mt-2 text-xs leading-5 text-muted">{authError || '请确认 MyKnowledgeAI 后端已启动。'}</p>
          <Button className="mt-4" size="sm" onClick={() => void reload()}>重试</Button>
        </div>
      </div>
    )
  }

  if (phase === 'authenticated' || phase === 'disabled') {
    return (
      <div className="flex h-screen items-center justify-center bg-canvas text-sm text-muted">
        <div className="flex items-center gap-2"><Spinner />正在进入工作台…</div>
      </div>
    )
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas p-4 sm:p-6">
      <div className="grid w-full max-w-4xl overflow-hidden rounded-2xl border border-line bg-surface shadow-sm lg:grid-cols-[1.05fr_0.95fr]">
        <section className="hidden flex-col justify-between bg-ink p-10 text-white lg:flex">
          <div>
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-white/10">
                <BookOpenText className="h-4.5 w-4.5" />
              </div>
              <span className="text-sm font-semibold tracking-tight">MyKnowledgeAI</span>
            </div>
            <h2 className="mt-14 max-w-xs text-[28px] font-semibold leading-tight tracking-tight">
              你的知识，
              <br />
              留在本机。
            </h2>
            <p className="mt-4 max-w-xs text-sm leading-6 text-white/60">
              把收藏、阅读和提问收进一个可检索的个人知识工作台。
            </p>
          </div>
          <div className="space-y-2.5 text-xs text-white/55">
            <div className="flex items-center gap-2"><span className="h-1 w-1 rounded-full bg-white/50" />本地优先，数据由你掌控</div>
            <div className="flex items-center gap-2"><span className="h-1 w-1 rounded-full bg-white/50" />回答带引用，可回到原文</div>
            <div className="flex items-center gap-2"><span className="h-1 w-1 rounded-full bg-white/50" />让收集、复习与自动化持续发生</div>
          </div>
        </section>

        <section className="p-7 sm:p-10">
          <div className="mb-8 flex items-center gap-2 lg:hidden">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-ink text-white">
              <BookOpenText className="h-4 w-4" />
            </div>
            <span className="text-sm font-semibold">MyKnowledgeAI</span>
          </div>
          <h1 className="text-[22px] font-semibold tracking-tight text-ink">
            {mode === 'login' ? '登录工作台' : '创建账号'}
          </h1>
          <p className="mt-1.5 text-sm text-muted">
            {mode === 'login' ? '继续你的知识库与问答。' : '注册后直接登录；第一个账号为管理员。'}
          </p>

          <div className="mt-6 inline-flex rounded-lg bg-muted-bg p-1" role="tablist" aria-label="登录或注册">
            {(['login', 'register'] as Mode[]).map((item) => (
              <button
                key={item}
                type="button"
                role="tab"
                aria-selected={mode === item}
                onClick={() => switchMode(item)}
                className={cn(
                  'h-8 rounded-md px-3 text-xs font-medium transition-colors',
                  mode === item ? 'bg-surface text-ink shadow-sm' : 'text-muted hover:text-ink',
                )}
              >
                {item === 'login' ? '登录' : '注册'}
              </button>
            ))}
          </div>

          <form className="mt-5 space-y-4" onSubmit={(e) => void submit(e)} noValidate>
            <Field label="用户名" htmlFor="login-username">
              <Input
                id="login-username"
                name="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="请输入用户名"
                autoComplete="username"
                autoFocus
                disabled={busy}
              />
            </Field>
            <Field
              label="密码"
              htmlFor="login-password"
              hint={mode === 'register' ? '用户名 3–32 位；密码至少 8 位，避免常见弱口令。' : undefined}
            >
              <PasswordInput
                id="login-password"
                name="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="请输入密码"
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                disabled={busy}
              />
            </Field>
            {error && (
              <div role="alert" className="rounded-lg border border-danger/20 bg-danger-soft px-3 py-2 text-xs leading-5 text-danger">
                {error}
              </div>
            )}
            <Button type="submit" className="w-full" disabled={busy}>
              {busy ? <Spinner /> : null}
              {busy ? (mode === 'login' ? '登录中…' : '注册中…') : (mode === 'login' ? '登录' : '注册并登录')}
              {!busy && <ArrowRight className="h-3.5 w-3.5" />}
            </Button>
          </form>

          <p className="mt-5 text-xs leading-5 text-muted">
            {mode === 'login' ? (
              <>还没有账号？<button type="button" className="text-accent hover:underline" onClick={() => switchMode('register')}>注册新用户</button></>
            ) : (
              <>已有账号？<button type="button" className="text-accent hover:underline" onClick={() => switchMode('login')}>返回登录</button></>
            )}
          </p>
          <p className="mt-2 text-xs leading-5 text-muted/80">
            忘记密码请联系管理员在「用户管理」中重置。
          </p>
        </section>
      </div>
    </div>
  )
}

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { apiGet, apiSend, isUnauthorized, setUnauthorizedHandler } from '../api/client'

export interface AuthUser {
  id: number
  username: string
  is_admin: boolean
}

export type AuthPhase = 'loading' | 'disabled' | 'authenticated' | 'unauthenticated' | 'error'

interface AuthContextValue {
  phase: AuthPhase
  user: AuthUser | null
  error: string
  login: (username: string, password: string) => Promise<void>
  register: (username: string, password: string) => Promise<void>
  logout: () => Promise<void>
  reload: () => Promise<void>
}

interface AuthStatus {
  auth_enabled?: boolean
  user_count?: number
}

interface AuthMe {
  auth_enabled?: boolean
  user?: AuthUser | null
}

interface LoginResult {
  token?: string
  username?: string
  user_id?: number
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const [phase, setPhase] = useState<AuthPhase>('loading')
  const [user, setUser] = useState<AuthUser | null>(null)
  const [error, setError] = useState('')

  const reload = useCallback(async () => {
    setPhase('loading')
    setError('')
    try {
      const status = await apiGet<AuthStatus>('/auth/status', { notifyAuth: false })
      if (!status.auth_enabled) {
        setUser(null)
        setPhase('disabled')
        return
      }
      try {
        const me = await apiGet<AuthMe>('/auth/me', { notifyAuth: false })
        if (me.user) {
          setUser(me.user)
          setPhase('authenticated')
        } else {
          setUser(null)
          setPhase('unauthenticated')
        }
      } catch (e) {
        if (isUnauthorized(e)) {
          setUser(null)
          setPhase('unauthenticated')
          return
        }
        throw e
      }
    } catch (e) {
      setError((e as Error).message || '无法连接后端')
      setPhase('error')
    }
  }, [])

  useEffect(() => {
    void reload()
  }, [reload])

  useEffect(() => {
    return setUnauthorizedHandler(() => {
      setUser(null)
      setPhase((prev) => (prev === 'disabled' ? prev : 'unauthenticated'))
    })
  }, [])

  const login = useCallback(async (username: string, password: string) => {
    const result = await apiSend<LoginResult>('/auth/login', 'POST', { username, password }, { notifyAuth: false })
    qc.clear()
    try {
      const me = await apiGet<AuthMe>('/auth/me', { notifyAuth: false })
      if (me.user) {
        setUser(me.user)
      } else {
        setUser({ id: result.user_id ?? 0, username: result.username ?? username, is_admin: false })
      }
    } catch {
      setUser({ id: result.user_id ?? 0, username: result.username ?? username, is_admin: false })
    }
    setPhase('authenticated')
    setError('')
  }, [qc])

  const register = useCallback(async (username: string, password: string) => {
    await apiSend('/auth/register', 'POST', { username, password }, { notifyAuth: false })
    await login(username, password)
  }, [login])

  const logout = useCallback(async () => {
    try {
      await apiSend('/auth/logout', 'POST', undefined, { notifyAuth: false })
    } catch {
      // 后端不可达也清掉本地会话，避免用户卡在已登录界面。
    }
    qc.clear()
    setUser(null)
    setPhase((prev) => (prev === 'disabled' ? prev : 'unauthenticated'))
  }, [qc])

  const value = useMemo<AuthContextValue>(
    () => ({ phase, user, error, login, register, logout, reload }),
    [phase, user, error, login, register, logout, reload],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be used within AuthProvider')
  return value
}

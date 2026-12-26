import createClient from 'openapi-fetch'
import type { paths } from './schema'
import type {
  ChunksResponse,
  DocumentDetail,
  DocumentsResponse,
  DocumentQuery,
  HealthResponse,
  SpacesResponse,
} from './types'

declare global {
  interface Window {
    MKAI_API_BASE?: string
  }
}

export function resolveApiBase(): string {
  const fallback = window.MKAI_API_BASE || (import.meta.env.VITE_API_BASE as string | undefined) || 'http://127.0.0.1:8000'
  let saved = ''
  try {
    saved = localStorage.getItem('mkai_api') || ''
  } catch {
    // localStorage can be unavailable in privacy mode
  }
  const fromQuery = new URLSearchParams(window.location.search).get('api')
  return (fromQuery || saved || fallback).replace(/\/+$/, '')
}

export const API_BASE = resolveApiBase()

export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export function isUnauthorized(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401
}

type UnauthorizedHandler = () => void
let unauthorizedHandler: UnauthorizedHandler | null = null

/** AuthProvider 注册；任何 API 返回 401 时切到未登录态。返回清理函数。 */
export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): () => void {
  unauthorizedHandler = handler
  return () => {
    if (unauthorizedHandler === handler) unauthorizedHandler = null
  }
}

function notifyUnauthorized() {
  unauthorizedHandler?.()
}

function detailMessage(detail: unknown): string | null {
  if (typeof detail === 'string' && detail.trim()) return detail
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => {
        if (typeof item === 'string') return item
        if (item && typeof item === 'object' && 'msg' in item) return String((item as { msg: unknown }).msg)
        return ''
      })
      .filter(Boolean)
    if (parts.length) return parts.join('；')
  }
  if (detail && typeof detail === 'object' && 'message' in detail) return String((detail as { message: unknown }).message)
  return null
}

async function readError(response: Response, fallback: string): Promise<string> {
  const data = await response.json().catch(() => null)
  if (data && typeof data === 'object' && 'detail' in data) {
    return detailMessage((data as { detail: unknown }).detail) || fallback
  }
  return fallback
}

interface RequestOptions {
  /** 登录探测等场景可关闭全局 401 事件，避免加载中被当成会话过期。 */
  notifyAuth?: boolean
}

export async function apiFetch(path: string, init: RequestInit = {}, options: RequestOptions = {}): Promise<Response> {
  const response = await fetch(API_BASE + path, {
    ...init,
    credentials: 'include',
  })
  if (response.status === 401 && options.notifyAuth !== false) notifyUnauthorized()
  return response
}

export async function ensureOk(response: Response, fallback = '请求失败'): Promise<Response> {
  if (response.ok) return response
  throw new ApiError(await readError(response, `${fallback}（HTTP ${response.status}）`), response.status)
}

export async function apiRequest<T>(path: string, init: RequestInit = {}, options: RequestOptions = {}): Promise<T> {
  const response = await apiFetch(path, init, options)
  if (!response.ok) {
    throw new ApiError(await readError(response, `请求失败（HTTP ${response.status}）`), response.status)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export function apiGet<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return apiRequest<T>(path, {}, options)
}

export function apiSend<T>(
  path: string,
  method: 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  body?: unknown,
  options: RequestOptions = {},
): Promise<T> {
  const init: RequestInit = { method }
  if (body !== undefined) {
    init.headers = { 'Content-Type': 'application/json' }
    init.body = JSON.stringify(body)
  }
  return apiRequest<T>(path, init, options)
}

export async function apiUpload<T>(path: string, form: FormData, options: RequestOptions = {}): Promise<T> {
  const response = await apiFetch(path, { method: 'POST', body: form }, options)
  if (!response.ok) {
    throw new ApiError(await readError(response, `上传失败（HTTP ${response.status}）`), response.status)
  }
  return (await response.json()) as T
}

/** openapi-fetch 与手写请求共用 Cookie 会话与 401 通知。 */
const typedApi = createClient<paths>({
  baseUrl: API_BASE,
  fetch: (request) => fetch(request, { credentials: 'include' }),
})

function errorMessage(error: unknown, fallback: string): string {
  if (error && typeof error === 'object' && 'detail' in error) {
    return detailMessage((error as { detail: unknown }).detail) || fallback
  }
  return fallback
}

function typedError(error: unknown, response: Response, fallback: string): ApiError {
  if (response.status === 401) notifyUnauthorized()
  return new ApiError(errorMessage(error, `${fallback}（HTTP ${response.status}）`), response.status)
}

export async function fetchDocuments(params: DocumentQuery = {}): Promise<DocumentsResponse> {
  const query: {
    limit?: number
    offset?: number
    space_id?: number
    q?: string
    status?: string
    tag?: string
  } = { limit: params.limit ?? 60, offset: params.offset ?? 0 }
  if (params.space_id !== undefined) query.space_id = params.space_id
  if (params.q) query.q = params.q
  if (params.status) query.status = params.status
  if (params.tag) query.tag = params.tag
  const { data, error, response } = await typedApi.GET('/documents', { params: { query } })
  if (error || !data) throw typedError(error, response, '文档列表加载失败')
  return data as unknown as DocumentsResponse
}

export async function fetchSpaces(): Promise<SpacesResponse> {
  const { data, error, response } = await typedApi.GET('/spaces', { params: { query: { include_archived: true } } })
  if (error || !data) throw typedError(error, response, '知识空间加载失败')
  return data as unknown as SpacesResponse
}

export async function fetchHealth(): Promise<HealthResponse> {
  const { data, error, response } = await typedApi.GET('/knowledge/health')
  if (error || !data) throw typedError(error, response, '健康度加载失败')
  return data as unknown as HealthResponse
}

export async function fetchDocument(documentId: number): Promise<DocumentDetail> {
  const { data, error, response } = await typedApi.GET('/documents/{document_id}', {
    params: { path: { document_id: documentId } },
  })
  if (error || !data) throw typedError(error, response, '文档详情加载失败')
  return data as unknown as DocumentDetail
}

export async function fetchChunks(documentId: number): Promise<ChunksResponse> {
  const { data, error, response } = await typedApi.GET('/documents/{document_id}/chunks', {
    params: { path: { document_id: documentId } },
  })
  if (error || !data) throw typedError(error, response, '分块加载失败')
  return data as unknown as ChunksResponse
}

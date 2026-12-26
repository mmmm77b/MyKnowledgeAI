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
  try {
    const saved = localStorage.getItem('mkai_api')
    if (saved) return saved
  } catch {
    // localStorage can be unavailable in privacy mode
  }
  const fromQuery = new URLSearchParams(window.location.search).get('api')
  return fromQuery || fallback
}

export const API_BASE = resolveApiBase()
const api = createClient<paths>({ baseUrl: API_BASE })

function errorMessage(error: unknown, fallback: string): string {
  if (error && typeof error === 'object' && 'detail' in error) {
    return String((error as { detail: unknown }).detail)
  }
  return fallback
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
  const { data, error } = await api.GET('/documents', { params: { query } })
  if (error) throw new Error(errorMessage(error, '文档列表加载失败'))
  return data as unknown as DocumentsResponse
}

export async function fetchSpaces(): Promise<SpacesResponse> {
  const { data, error } = await api.GET('/spaces', { params: { query: { include_archived: true } } })
  if (error) throw new Error(errorMessage(error, '知识空间加载失败'))
  return data as unknown as SpacesResponse
}

export async function fetchHealth(): Promise<HealthResponse> {
  const { data, error } = await api.GET('/knowledge/health')
  if (error) throw new Error(errorMessage(error, '健康度加载失败'))
  return data as unknown as HealthResponse
}

export async function fetchDocument(documentId: number): Promise<DocumentDetail> {
  const { data, error } = await api.GET('/documents/{document_id}', {
    params: { path: { document_id: documentId } },
  })
  if (error) throw new Error(errorMessage(error, '文档详情加载失败'))
  return data as unknown as DocumentDetail
}

export async function fetchChunks(documentId: number): Promise<ChunksResponse> {
  const { data, error } = await api.GET('/documents/{document_id}/chunks', {
    params: { path: { document_id: documentId } },
  })
  if (error) throw new Error(errorMessage(error, '分块加载失败'))
  return data as unknown as ChunksResponse
}

export async function apiGet<T>(path: string): Promise<T> {
  const resp = await fetch(API_BASE + path)
  const data = await resp.json().catch(() => ({}))
  if (!resp.ok) throw new Error(data?.detail || `HTTP ${resp.status}`)
  return data as T
}

export async function apiSend<T>(
  path: string,
  method: 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  body?: unknown,
): Promise<T> {
  const resp = await fetch(API_BASE + path, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await resp.json().catch(() => ({}))
  if (!resp.ok) throw new Error(data?.detail || `HTTP ${resp.status}`)
  return data as T
}

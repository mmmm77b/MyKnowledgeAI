export interface DocumentSummary {
  id: number
  title: string | null
  source_url?: string | null
  created_at?: string | null
  published_at?: string | null
  chunk_count?: number
  tldr?: string | null
  tags?: string[]
  has_note?: boolean
  status?: string
  recommend?: string | null
  difficulty?: string | null
  domain?: string | null
  enrich?: string
  enrich_error?: string | null
  space_id?: number
}

export interface DocumentsResponse {
  total: number
  limit: number
  offset: number
  documents: DocumentSummary[]
}

export interface Space {
  id: number
  name: string
  description?: string | null
  document_count?: number
  archived?: number | boolean
  sort_order?: number
}

export interface SpacesResponse {
  total: number
  ungrouped: number
  spaces: Space[]
}

export interface HealthResponse {
  documents: number
  chunks: number
  missing_vectors: number
  parse_warning_docs: number
  watch_enabled: number
  by_status?: Record<string, number>
  by_enrich?: Record<string, number>
  warning_items?: unknown[]
  failed_items?: unknown[]
  missing_vector_items?: unknown[]
}

export interface DocumentNote {
  tldr?: string
  problem?: string
  points?: string[]
  lecture?: string
}

export interface DocumentDetail extends DocumentSummary {
  filename?: string
  content?: string
  summary?: string | null
  space_id: number
  note?: DocumentNote | null
  parse_meta?: unknown
  enrich_error?: string | null
}

export interface ChunkItem {
  id?: number
  chunk_index: number
  content: string
  vector_status?: string
  created_at?: string
}

export interface ChunksResponse {
  document_id: number
  filename?: string
  total_chunks: number
  chunks: ChunkItem[]
}

export interface DocumentQuery {
  limit?: number
  offset?: number
  space_id?: number
  q?: string
  status?: string
  tag?: string
}

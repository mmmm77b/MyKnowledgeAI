import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Archive, ArchiveRestore, ArrowDown, ArrowUp, Pencil, Plus, Trash2, X } from 'lucide-react'
import { apiSend } from '../../api/client'
import type { Space } from '../../api/types'
import { Dialog } from '../../components/Dialog'
import { Button, Input, Textarea } from '../../components/ui'
import { cn } from '../../lib/utils'

export function SpaceManagerDialog({
  open,
  onClose,
  spaces,
  onSpaceUnavailable,
}: {
  open: boolean
  onClose: () => void
  spaces: Space[]
  onSpaceUnavailable?: (id: number) => void
}) {
  const qc = useQueryClient()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [editName, setEditName] = useState('')
  const [editDesc, setEditDesc] = useState('')
  const [deleteId, setDeleteId] = useState<number | null>(null)

  useEffect(() => {
    if (!open) return
    setName('')
    setDescription('')
    setMsg('')
    setBusy(false)
    setEditingId(null)
    setDeleteId(null)
  }, [open])

  async function refresh() {
    await qc.invalidateQueries({ queryKey: ['spaces'] })
    await qc.invalidateQueries({ queryKey: ['documents'] })
    await qc.invalidateQueries({ queryKey: ['health'] })
    await qc.invalidateQueries({ queryKey: ['document'] })
  }

  async function create() {
    const value = name.trim()
    if (!value) {
      setMsg('请输入知识空间名称')
      return
    }
    setBusy(true)
    setMsg('')
    try {
      await apiSend('/spaces', 'POST', { name: value, description: description.trim() })
      setName('')
      setDescription('')
      await refresh()
      setMsg(`已新建空间「${value}」`)
    } catch (e) {
      setMsg('新建失败：' + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  function startEdit(space: Space) {
    setEditingId(space.id)
    setEditName(space.name)
    setEditDesc(space.description || '')
    setMsg('')
    setDeleteId(null)
  }

  async function saveEdit(space: Space) {
    const value = editName.trim()
    if (!value) {
      setMsg('知识空间名称不能为空')
      return
    }
    setBusy(true)
    setMsg('')
    try {
      await apiSend(`/spaces/${space.id}`, 'PATCH', { name: value, description: editDesc.trim() })
      setEditingId(null)
      await refresh()
      setMsg(`已保存空间「${value}」`)
    } catch (e) {
      setMsg('保存失败：' + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function toggleArchive(space: Space) {
    const next = !space.archived
    setBusy(true)
    setMsg('')
    try {
      await apiSend(`/spaces/${space.id}`, 'PATCH', { archived: next })
      if (next) onSpaceUnavailable?.(space.id)
      await refresh()
      setMsg(next ? `已归档空间「${space.name}」` : `已恢复空间「${space.name}」`)
    } catch (e) {
      setMsg('操作失败：' + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function remove(space: Space) {
    setBusy(true)
    setMsg('')
    try {
      await apiSend(`/spaces/${space.id}`, 'DELETE')
      setDeleteId(null)
      onSpaceUnavailable?.(space.id)
      await refresh()
      setMsg(`已删除空间「${space.name}」，其中文档已移回未分组`)
    } catch (e) {
      setMsg('删除失败：' + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function move(index: number, delta: number) {
    const target = index + delta
    if (target < 0 || target >= spaces.length) return
    const reordered = [...spaces]
    const [item] = reordered.splice(index, 1)
    reordered.splice(target, 0, item)
    setBusy(true)
    setMsg('')
    try {
      for (let i = 0; i < reordered.length; i++) {
        if (Number(reordered[i].sort_order ?? 0) !== i) {
          await apiSend(`/spaces/${reordered[i].id}`, 'PATCH', { sort_order: i })
        }
      }
      await refresh()
      setMsg('排序已保存')
    } catch (e) {
      setMsg('排序失败：' + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const activeCount = spaces.filter((space) => !space.archived).length

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="知识空间管理"
      description="空间用于给文档分组；归档后不在左栏显示，但文档仍可被检索。删除空间不会删除文档。"
      maxWidth="max-w-2xl"
      footer={<Button variant="outline" onClick={onClose}>关闭</Button>}
    >
      <div className="space-y-4">
        <div className="rounded-xl border border-line bg-canvas/50 p-3">
          <div className="mb-2 text-xs font-semibold text-ink">新建空间</div>
          <div className="grid gap-2 sm:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)_auto]">
            <Input
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="空间名称（最多 40 字）"
              aria-label="新空间名称"
              maxLength={40}
              disabled={busy}
            />
            <Input
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="说明（可选，最多 200 字）"
              aria-label="新空间说明"
              maxLength={200}
              disabled={busy}
            />
            <Button size="sm" onClick={() => void create()} disabled={busy || !name.trim()}>
              <Plus className="h-3.5 w-3.5" />新建
            </Button>
          </div>
        </div>

        {msg && (
          <div role="status" className={cn('rounded-lg px-3 py-2 text-xs leading-5', msg.includes('失败') ? 'bg-danger-soft text-danger' : 'bg-accent-soft text-accent')}>
            {msg}
          </div>
        )}

        <div className="flex items-center justify-between text-xs text-muted">
          <span>共 {spaces.length} 个空间 · 启用 {activeCount} 个</span>
          <span>排序按列表从上到下生效</span>
        </div>

        <div className="max-h-[52vh] space-y-2 overflow-y-auto pr-0.5">
          {spaces.length === 0 && (
            <div className="rounded-xl border border-dashed border-line px-4 py-8 text-center text-xs text-muted">
              还没有知识空间，先在上面新建一个。
            </div>
          )}
          {spaces.map((space, index) => (
            <div key={space.id} className={cn('rounded-xl border border-line p-3', space.archived && 'bg-muted-bg/50')}>
              {editingId === space.id ? (
                <div className="space-y-2">
                  <div className="grid gap-2 sm:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)]">
                    <Input value={editName} onChange={(event) => setEditName(event.target.value)} maxLength={40} aria-label={`${space.name} 的新名称`} autoFocus />
                    <Textarea value={editDesc} onChange={(event) => setEditDesc(event.target.value)} rows={1} maxLength={200} placeholder="说明（可选）" aria-label={`${space.name} 的新说明`} className="min-h-9 py-1.5" />
                  </div>
                  <div className="flex items-center gap-2">
                    <Button size="sm" disabled={busy || !editName.trim()} onClick={() => void saveEdit(space)}>保存</Button>
                    <Button size="sm" variant="ghost" onClick={() => setEditingId(null)} disabled={busy}><X className="h-3.5 w-3.5" />取消</Button>
                  </div>
                </div>
              ) : (
                <div className="flex flex-wrap items-start gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-sm font-medium text-ink">{space.name}</span>
                      {space.archived ? <span className="rounded-full bg-muted-bg px-2 py-0.5 text-[11px] text-muted">已归档</span> : null}
                      <span className="text-[11px] text-muted">{space.document_count ?? 0} 篇文档</span>
                    </div>
                    {space.description && <p className="mt-1 line-clamp-2 text-xs leading-5 text-muted">{space.description}</p>}
                  </div>
                  <div className="flex shrink-0 items-center gap-0.5">
                    <Button variant="ghost" size="icon" title="上移" aria-label={`上移 ${space.name}`} disabled={busy || index === 0} onClick={() => void move(index, -1)}>
                      <ArrowUp className="h-3.5 w-3.5" />
                    </Button>
                    <Button variant="ghost" size="icon" title="下移" aria-label={`下移 ${space.name}`} disabled={busy || index === spaces.length - 1} onClick={() => void move(index, 1)}>
                      <ArrowDown className="h-3.5 w-3.5" />
                    </Button>
                    <Button variant="ghost" size="icon" title="编辑" aria-label={`编辑 ${space.name}`} disabled={busy} onClick={() => startEdit(space)}>
                      <Pencil className="h-3.5 w-3.5" />
                    </Button>
                    <Button variant="ghost" size="icon" title={space.archived ? '恢复' : '归档'} aria-label={space.archived ? `恢复 ${space.name}` : `归档 ${space.name}`} disabled={busy} onClick={() => void toggleArchive(space)}>
                      {space.archived ? <ArchiveRestore className="h-3.5 w-3.5" /> : <Archive className="h-3.5 w-3.5" />}
                    </Button>
                    <Button variant="ghost" size="icon" title="删除" aria-label={`删除 ${space.name}`} disabled={busy} onClick={() => { setDeleteId(space.id); setMsg(''); setEditingId(null) }}>
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                </div>
              )}

              {deleteId === space.id && (
                <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-danger/20 bg-danger-soft px-3 py-2 text-xs leading-5 text-danger">
                  <span className="min-w-0 flex-1">删除后，{space.document_count ?? 0} 篇文档会移回「未分组」，不会删除文档。</span>
                  <Button size="sm" className="bg-danger hover:bg-danger/90" disabled={busy} onClick={() => void remove(space)}>确认删除</Button>
                  <Button size="sm" variant="ghost" disabled={busy} onClick={() => setDeleteId(null)}>取消</Button>
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </Dialog>
  )
}

import { ArrowUpRight, Construction } from 'lucide-react'
import { NAV_ITEMS } from '../app/nav'
import { Button } from '../components/ui'

export function PlaceholderPage({ path }: { path: string }) {
  const item = NAV_ITEMS.find((x) => x.path === path)
  const title = item?.label ?? '工作台'
  const hint = item?.hint ?? ''
  return (
    <div className="flex h-full flex-col">
      <header className="flex h-16 shrink-0 items-center justify-between border-b border-line bg-surface px-6">
        <div>
          <div className="text-[11px] font-medium uppercase tracking-[0.18em] text-muted">MyKnowledgeAI</div>
          <h1 className="text-[17px] font-semibold tracking-tight">{title}</h1>
        </div>
        <span className="rounded-full bg-muted-bg px-2.5 py-1 text-[11px] text-muted">新前端 · 迁移中</span>
      </header>
      <div className="flex flex-1 items-center justify-center p-6">
        <div className="w-full max-w-md rounded-2xl border border-line bg-surface p-7 text-center shadow-[0_18px_50px_-30px_rgba(15,23,42,0.25)]">
          <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-accent-soft text-accent">
            <Construction className="h-5 w-5" />
          </div>
          <h2 className="text-base font-semibold">{title} · 即将迁入统一工作台</h2>
          <p className="mt-2 text-sm leading-6 text-muted">{hint}。页面会按统一组件与数据接口重新实现。</p>
          {item && (
            <Button className="mt-5" onClick={() => { window.location.href = item.legacy }}>
              先用旧版{title}
              <ArrowUpRight className="h-4 w-4" />
            </Button>
          )}
        </div>
      </div>
    </div>
  )
}

import type { ReactNode } from 'react'

export function SettingsCard({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <section className="rounded-2xl border border-line bg-surface p-4">
      <div className="text-sm font-semibold">{title}</div>
      {hint && <div className="mb-3 mt-0.5 text-[11px] text-muted">{hint}</div>}
      <div className="space-y-2">{children}</div>
    </section>
  )
}

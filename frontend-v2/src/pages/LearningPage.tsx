import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { GraduationCap, ListChecks, RotateCcw, Sparkles } from 'lucide-react'
import { apiGet, apiSend } from '../api/client'
import { Badge, Button, EmptyState, MarkdownContent, Skeleton } from '../components/ui'

interface QuizItem { question: string; options: string[]; answer_index: number; explanation?: string }
interface Lesson {
  topic?: string; level?: string; explanation?: string; key_points?: string[]; quiz?: QuizItem[]
  sources?: Array<{ title?: string; document_id?: number }>; error?: string
}
interface PlanStep { title: string; [key: string]: unknown }
interface Plan {
  id?: number; title?: string; topic?: string; goal?: string; level?: string
  steps?: PlanStep[]; completed_steps?: unknown[]; progress?: number
}
interface ReviewItem { topic: string; priority?: string; correct?: number; total?: number; accuracy?: number; action?: string; suggested_level?: string }
interface AttemptsData { mastery?: { total?: number; accuracy?: number; by_topic?: Record<string, { total?: number; correct?: number; accuracy?: number }> } }

const LEVELS = [['beginner', '入门'], ['intermediate', '进阶'], ['advanced', '高阶']]

export function LearningPage() {
  const qc = useQueryClient()
  const [topic, setTopic] = useState('')
  const [level, setLevel] = useState('beginner')
  const [busy, setBusy] = useState(false)
  const [lesson, setLesson] = useState<Lesson | null>(null)
  const [plan, setPlan] = useState<Plan | null>(null)
  const [error, setError] = useState('')
  const [chosen, setChosen] = useState<Record<number, number>>({})
  const [feedback, setFeedback] = useState<Record<number, { ok: boolean; text: string }>>({})
  const [planMsg, setPlanMsg] = useState('')

  const attemptsQuery = useQuery({ queryKey: ['learn-attempts'], queryFn: () => apiGet<AttemptsData>('/learn/attempts?limit=10') })
  const reviewQuery = useQuery({ queryKey: ['learn-review'], queryFn: () => apiGet<{ items: ReviewItem[]; total_topics?: number; need_review?: number }>('/learn/review') })
  const plansQuery = useQuery({ queryKey: ['learn-plans'], queryFn: () => apiGet<{ plans: Plan[] }>('/learn/plans?limit=8') })

  async function explain(t = topic, lvl = level) {
    const value = t.trim()
    if (!value) { setError('请输入想学的主题'); return }
    setBusy(true); setError(''); setLesson(null); setChosen({}); setFeedback({})
    try {
      const data = await apiSend<Lesson>('/learn', 'POST', { topic: value, level: lvl, top_k: 3 })
      setLesson(data)
      if (data.error) setError(data.error)
    } catch (e) { setError('生成失败：' + (e as Error).message) } finally { setBusy(false) }
  }

  async function generatePlan() {
    const value = topic.trim()
    if (!value) { setError('请输入想学的主题'); return }
    setBusy(true); setPlanMsg('正在生成学习计划…'); setError('')
    try {
      const data = await apiSend<Plan>('/learn/plan', 'POST', { topic: value, level, top_k: 3 })
      setPlan(data)
      setPlanMsg(data.id ? `学习计划 #${data.id} 已创建` : '')
      await qc.invalidateQueries({ queryKey: ['learn-plans'] })
    } catch (e) { setPlanMsg('生成失败：' + (e as Error).message) } finally { setBusy(false) }
  }

  async function answer(qi: number, qiIndex: number) {
    if (!lesson?.quiz) return
    const q = lesson.quiz[qi]
    const ok = qiIndex === q.answer_index
    setChosen((p) => ({ ...p, [qi]: qiIndex }))
    setFeedback((p) => ({ ...p, [qi]: { ok, text: (ok ? '回答正确。 ' : '回答错误。 ') + (q.explanation || '') } }))
    try {
      await apiSend('/learn/attempts', 'POST', {
        topic: lesson.topic || '', level: lesson.level || level,
        question: q.question, selected_index: qiIndex, answer_index: q.answer_index,
      })
      await qc.invalidateQueries({ queryKey: ['learn-attempts'] })
      await qc.invalidateQueries({ queryKey: ['learn-review'] })
    } catch { /* 记录失败不影响答题反馈 */ }
  }

  const mastery = attemptsQuery.data?.mastery
  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="h-16 shrink-0 border-b border-line bg-surface px-6 pt-3">
        <div className="text-[11px] font-medium uppercase tracking-[0.16em] text-muted">工作台 / 学习</div>
        <h1 className="text-[17px] font-semibold tracking-tight">学习讲解与复习</h1>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        <div className="mx-auto max-w-5xl space-y-4">
          <section className="rounded-2xl border border-line bg-surface p-4">
            <div className="flex flex-wrap gap-2">
              <input value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="想学的主题，比如：RAG 的核心流程" className="h-9 min-w-[240px] flex-1 rounded-lg border border-line px-3 text-sm" />
              <select value={level} onChange={(e) => setLevel(e.target.value)} className="h-9 rounded-lg border border-line bg-surface px-2.5 text-xs">
                {LEVELS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
              <Button onClick={() => void explain()} disabled={busy}><Sparkles className="h-3.5 w-3.5" />讲解 + 自测</Button>
              <Button variant="outline" onClick={() => void generatePlan()} disabled={busy}><ListChecks className="h-3.5 w-3.5" />生成学习计划</Button>
            </div>
            {error && <div className="mt-3 rounded-lg bg-danger-soft px-3 py-2 text-xs text-danger">{error}</div>}
            {planMsg && <div className="mt-2 text-xs text-muted">{planMsg}</div>}
          </section>

          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_280px]">
            <div className="space-y-4">
              {busy && !lesson && <div className="rounded-2xl border border-line bg-surface p-4"><Skeleton className="h-4 w-3/4" /><Skeleton className="mt-2 h-24 w-full" /></div>}
              {lesson && (
                <section className="rounded-2xl border border-line bg-surface p-5">
                  <div className="mb-2 flex items-center gap-2"><GraduationCap className="h-4 w-4 text-accent" /><span className="text-sm font-semibold">学习讲解 · {lesson.topic}</span><Badge variant="accent">{lesson.level || level}</Badge></div>
                  {lesson.explanation && <MarkdownContent>{lesson.explanation}</MarkdownContent>}
                  {lesson.key_points && lesson.key_points.length > 0 && (
                    <div className="mt-4 rounded-xl bg-accent-soft/50 p-3"><div className="mb-1 text-xs font-semibold text-muted">关键要点</div><ul className="space-y-1 text-[13px] leading-6 text-ink/85">{lesson.key_points.map((p, i) => <li key={i}>• {p}</li>)}</ul></div>
                  )}
                  {lesson.quiz && lesson.quiz.length > 0 && (
                    <div className="mt-5 space-y-4">
                      <div className="text-xs font-semibold text-muted">自测题（{lesson.quiz.length} 题）</div>
                      {lesson.quiz.map((q, qi) => (
                        <div key={qi} className="rounded-xl border border-line p-3.5">
                          <div className="text-[13px] font-medium text-ink">{qi + 1}. {q.question}</div>
                          <div className="mt-2 space-y-1.5">
                            {q.options.map((opt, oi) => (
                              <button key={oi} disabled={chosen[qi] !== undefined} onClick={() => void answer(qi, oi)} className={`block w-full rounded-lg border px-3 py-1.5 text-left text-xs transition-colors ${chosen[qi] === oi ? (feedback[qi]?.ok ? 'border-success/30 bg-success-soft' : 'border-danger/30 bg-danger-soft') : 'border-line hover:bg-muted-bg'}`}>
                                {String.fromCharCode(65 + oi)}. {opt}
                              </button>
                            ))}
                          </div>
                          {feedback[qi] && <div className={`mt-2 text-xs ${feedback[qi].ok ? 'text-success' : 'text-danger'}`}>{feedback[qi].text}</div>}
                        </div>
                      ))}
                    </div>
                  )}
                  {lesson.sources && lesson.sources.length > 0 && <div className="mt-4 text-[11px] text-muted">参考资料：{lesson.sources.map((s, i) => `[${i + 1}] ${s.title || ''}`).join(' · ')}</div>}
                </section>
              )}

              {plan && (
                <section className="rounded-2xl border border-line bg-surface p-4">
                  <div className="flex items-center gap-2 text-sm font-semibold"><ListChecks className="h-4 w-4 text-accent" />{plan.title || plan.topic || '学习计划'}</div>
                  {plan.goal && <div className="mt-1 text-xs text-muted">目标：{plan.goal}</div>}
                  {plan.steps?.map((step, i) => <div key={i} className="mt-2 rounded-lg bg-canvas/60 px-3 py-2 text-xs text-ink"><span className="mr-1 text-muted">{i + 1}.</span>{step.title}</div>)}
                </section>
              )}
            </div>

            <aside className="space-y-4">
              <section className="rounded-xl border border-line bg-surface p-3.5">
                <div className="text-xs font-semibold text-muted">学习掌握度</div>
                {attemptsQuery.isLoading && <Skeleton className="mt-2 h-10 w-full" />}
                {!mastery?.total && <div className="mt-2 text-[11px] text-muted">还没有答题记录。</div>}
                {mastery?.total ? <><div className="mt-2 text-sm">已答 {mastery.total} 题 · 正确率 {Math.round((mastery.accuracy || 0) * 100)}%</div>
                  <div className="mt-2 space-y-1 text-[11px] text-muted">{Object.entries(mastery.by_topic || {}).map(([t, m]) => <div key={t}>{t}：{m.correct ?? 0}/{m.total ?? 0}（{Math.round((m.accuracy || 0) * 100)}%）</div>)}</div></> : null}
              </section>
              <section className="rounded-xl border border-line bg-surface p-3.5">
                <div className="text-xs font-semibold text-muted">复习建议</div>
                {reviewQuery.data?.items?.length ? reviewQuery.data.items.map((item) => (
                  <div key={item.topic} className="mt-2 border-t border-line pt-2 text-[11px] leading-5 text-muted first:border-0 first:pt-0">
                    <div className="font-medium text-ink">[{item.priority || 'review'}] {item.topic}</div>
                    <div>{item.correct ?? 0}/{item.total ?? 0} · {item.action || ''} · 建议 {item.suggested_level || ''}</div>
                    <button className="mt-1 inline-flex items-center gap-1 text-accent" onClick={() => { setTopic(item.topic); setLevel(item.suggested_level || 'beginner'); void explain(item.topic, item.suggested_level || 'beginner') }}><RotateCcw className="h-3 w-3" />重新学习</button>
                  </div>
                )) : <div className="mt-2 text-[11px] text-muted">暂无复习建议。</div>}
              </section>
              <section className="rounded-xl border border-line bg-surface p-3.5">
                <div className="text-xs font-semibold text-muted">最近学习计划</div>
                {plansQuery.data?.plans?.slice(0, 5).map((p) => <button key={p.id} onClick={() => setPlan(p)} className="mt-2 block w-full text-left text-[11px] text-muted hover:text-accent">#{p.id} {p.title || p.topic} · {Math.round((p.progress || 0) * 100)}%</button>)}
                {!plansQuery.data?.plans?.length && <div className="mt-2 text-[11px] text-muted">暂无学习计划。</div>}
              </section>
            </aside>
          </div>
          {!lesson && !plan && !busy && <EmptyState icon={GraduationCap} title="让 AI 讲一节只属于你的课" description="输入一个主题，选择难度，生成讲解与自测题。" />}
        </div>
      </div>
    </div>
  )
}

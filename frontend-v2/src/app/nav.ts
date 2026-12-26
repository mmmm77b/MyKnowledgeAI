import {
  Bot,
  Clock3,
  Database,
  LibraryBig,
  MessageSquare,
  Settings2,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

export interface NavItem {
  path: string
  label: string
  hint: string
  icon: LucideIcon
  legacy: string
}

export const NAV_ITEMS: NavItem[] = [
  { path: '/knowledge', label: '知识库', hint: '空间、文档与数据源', icon: LibraryBig, legacy: '../library.html' },
  { path: '/chat', label: '问答', hint: '带引用的知识库问答', icon: MessageSquare, legacy: '../index.html' },
  { path: '/agent', label: 'Agent', hint: '工具调用与多步执行', icon: Bot, legacy: '../agent.html' },
  { path: '/automations', label: '自动化', hint: '定时研究与简报', icon: Clock3, legacy: '../automations.html' },
  { path: '/sources', label: '数据源', hint: '采集源与同步配置', icon: Database, legacy: '../sources.html' },
  { path: '/settings', label: '设置', hint: '模型与应用设置', icon: Settings2, legacy: '../settings.html' },
]

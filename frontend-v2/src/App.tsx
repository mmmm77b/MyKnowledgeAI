import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createHashRouter, Navigate, RouterProvider } from 'react-router-dom'
import { AppShell } from './app/AppShell'
import { RequireAuth } from './app/RequireAuth'
import { AuthProvider } from './auth/AuthProvider'
import { KnowledgePage } from './pages/KnowledgePage'
import { ChatPage } from './pages/ChatPage'
import { AgentPage } from './pages/AgentPage'
import { AutomationsPage } from './pages/AutomationsPage'
import { SourcesPage } from './pages/SourcesPage'
import { SettingsPage } from './pages/SettingsPage'
import { AdminPage, HotspotsPage, NotificationsPage } from './pages/MorePages'
import { LearningPage } from './pages/LearningPage'
import { LoginPage } from './pages/LoginPage'
import { ToastProvider } from './components/Toast'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 20_000,
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
})

const router = createHashRouter([
  {
    path: '/login',
    element: <LoginPage />,
  },
  {
    element: <RequireAuth />,
    children: [
      {
        path: '/',
        element: <AppShell />,
        children: [
          { index: true, element: <Navigate to="/knowledge" replace /> },
          { path: 'knowledge', element: <KnowledgePage /> },
          { path: 'chat', element: <ChatPage /> },
          { path: 'hotspots', element: <HotspotsPage /> },
          { path: 'learn', element: <LearningPage /> },
          { path: 'agent', element: <AgentPage /> },
          { path: 'automations', element: <AutomationsPage /> },
          { path: 'sources', element: <SourcesPage /> },
          { path: 'notifications', element: <NotificationsPage /> },
          { path: 'settings', element: <SettingsPage /> },
          { path: 'admin', element: <AdminPage /> },
          { path: '*', element: <Navigate to="/knowledge" replace /> },
        ],
      },
    ],
  },
])

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <ToastProvider>
          <RouterProvider router={router} />
        </ToastProvider>
      </AuthProvider>
    </QueryClientProvider>
  )
}

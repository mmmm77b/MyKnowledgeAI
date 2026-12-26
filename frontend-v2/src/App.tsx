import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createHashRouter, Navigate, RouterProvider } from 'react-router-dom'
import { AppShell } from './app/AppShell'
import { KnowledgePage } from './pages/KnowledgePage'
import { PlaceholderPage } from './pages/PlaceholderPage'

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
    path: '/',
    element: <AppShell />,
    children: [
      { index: true, element: <Navigate to="/knowledge" replace /> },
      { path: 'knowledge', element: <KnowledgePage /> },
      { path: 'chat', element: <PlaceholderPage path="/chat" /> },
      { path: 'agent', element: <PlaceholderPage path="/agent" /> },
      { path: 'automations', element: <PlaceholderPage path="/automations" /> },
      { path: 'sources', element: <PlaceholderPage path="/sources" /> },
      { path: 'settings', element: <PlaceholderPage path="/settings" /> },
      { path: '*', element: <Navigate to="/knowledge" replace /> },
    ],
  },
])

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  )
}

import { lazy, Suspense, type ReactNode } from 'react'
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ApiError } from './lib/api'
import { AuthProvider, useAuth } from './lib/auth'
import { ToastProvider } from './components/ui/Toast'
import { TopNav } from './components/TopNav'
import { LoadingBlock } from './components/ui/Feedback'
import { ErrorBoundary } from './components/ErrorBoundary'
import { ForgotPasswordPage, LoginPage, RegisterPage, ResetPasswordPage } from './pages/Auth'

const Overview = lazy(() => import('./pages/Overview'))
const DataPage = lazy(() => import('./pages/Data'))
const DocumentsPage = lazy(() => import('./pages/Documents'))
const MLPage = lazy(() => import('./pages/ML'))
const AgentsPage = lazy(() => import('./pages/Agents'))
const ReportsPage = lazy(() => import('./pages/Reports'))
const AboutPage = lazy(() => import('./pages/About'))
const ProfilePage = lazy(() => import('./pages/Profile'))
const AdminPage = lazy(() => import('./pages/Admin'))
const NotFound = lazy(() => import('./pages/NotFound'))

export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        refetchOnWindowFocus: false,
        retry: (n, e) => !(e instanceof ApiError && e.status >= 400 && e.status < 500) && n < 2,
      },
    },
  })
}

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth()
  const loc = useLocation()
  if (loading) return <div className="mx-auto max-w-[1320px] px-6 py-16"><LoadingBlock rows={6} label="Checking your session" /></div>
  if (!user) return <Navigate to="/login" replace state={{ from: loc.pathname + loc.search }} />
  return <>{children}</>
}

function RequireAdmin({ children }: { children: ReactNode }) {
  const { can } = useAuth()
  return can('admin') ? <>{children}</> : <Navigate to="/" replace />
}

function Shell() {
  const loc = useLocation()
  return (
    <div className="min-h-screen">
      <TopNav />
      <main id="main" className="mx-auto max-w-[1320px] px-4 pb-24 pt-8 md:px-6 md:pt-10">
        <ErrorBoundary resetKey={loc.pathname}>
          <Suspense fallback={<LoadingBlock rows={8} />}>
            <Outlet />
          </Suspense>
        </ErrorBoundary>
      </main>
    </div>
  )
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route element={<RequireAuth><Shell /></RequireAuth>}>
        <Route index element={<Overview />} />
        <Route path="data" element={<DataPage />} />
        <Route path="data/:id" element={<DataPage />} />
        <Route path="documents" element={<DocumentsPage />} />
        <Route path="ml" element={<MLPage />} />
        <Route path="agents" element={<AgentsPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="about" element={<AboutPage />} />
        <Route path="profile" element={<ProfilePage />} />
        <Route path="admin" element={<RequireAdmin><AdminPage /></RequireAdmin>} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  )
}

const queryClient = makeQueryClient()

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <ToastProvider>
          <AuthProvider>
            <AppRoutes />
          </AuthProvider>
        </ToastProvider>
      </BrowserRouter>
    </QueryClientProvider>
  )
}

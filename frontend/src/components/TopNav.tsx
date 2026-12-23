import { useState } from 'react'
import { Link, NavLink, useLocation, useNavigate } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { Bell, ChevronDown, KeyRound, LogOut, Menu, ShieldCheck, UserRound, X } from 'lucide-react'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { ago } from '../lib/format'
import { Logo } from './Logo'
import { Popover } from './Popover'

export const NAV = [
  { to: '/', label: 'Overview', end: true },
  { to: '/data', label: 'Data Intelligence' },
  { to: '/documents', label: 'Documents' },
  { to: '/ml', label: 'ML Studio' },
  { to: '/agents', label: 'AI Agents' },
  { to: '/reports', label: 'Reports' },
]

interface Notice { kind: string; level: 'action' | 'error' | 'warning' | 'info'; title: string; detail: string; link: string; at: string }

const linkCls = ({ isActive }: { isActive: boolean }) =>
  `group relative inline-flex h-14 items-center px-0.5 text-[13.5px] transition-colors duration-200 ${isActive ? 'text-ink' : 'text-ink-2 hover:text-ink'}`

function Underline({ active }: { active: boolean }) {
  return (
    <span aria-hidden className={`absolute inset-x-0 bottom-0 h-[2px] origin-left bg-petrol transition-transform duration-[220ms] ease-[var(--ease-out-soft)] ${active ? 'scale-x-100' : 'scale-x-0 group-hover:scale-x-100 group-hover:bg-rule-strong'}`} />
  )
}

function Notifications() {
  const { data = [], isLoading } = useQuery({ queryKey: ['notifications'], queryFn: () => api<Notice[]>('/notifications'), refetchInterval: 20000 })
  const navigate = useNavigate()
  const urgent = data.filter((n) => n.level === 'action' || n.level === 'error').length
  const dot = { action: 'bg-warn', error: 'bg-bad', warning: 'bg-warn', info: 'bg-rule-strong' }
  return (
    <Popover label={`Notifications${urgent ? `, ${urgent} need attention` : ''}`} width="w-[360px]"
      trigger={() => (
        <span className="relative">
          <Bell size={17} />
          {urgent > 0 && <span className="absolute -right-1.5 -top-1.5 min-w-4 rounded-full bg-petrol px-1 text-center font-mono text-[10px] leading-4 text-white">{urgent}</span>}
        </span>
      )}>
      {(close) => (
        <div>
          <div className="flex items-center justify-between border-b border-rule px-4 py-2.5">
            <span className="eyebrow">Notifications</span>
            <span className="text-[12px] text-ink-3">{data.length} recent</span>
          </div>
          <ul className="max-h-[60vh] overflow-auto">
            {isLoading && <li className="px-4 py-6 text-sm text-ink-3">Loading…</li>}
            {!isLoading && data.length === 0 && <li className="px-4 py-6 text-sm text-ink-3">Nothing needs your attention.</li>}
            {data.map((n, i) => (
              <li key={i}>
                <button type="button" onClick={() => { close(); navigate(n.link) }}
                  className="flex w-full gap-3 border-b border-rule px-4 py-3 text-left transition-colors last:border-0 hover:bg-wash focus-visible:bg-wash">
                  <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${dot[n.level]}`} aria-hidden />
                  <span className="min-w-0 flex-1">
                    <span className="block text-[13px] font-medium text-ink">{n.title}</span>
                    <span className="block truncate text-[12px] text-ink-3">{n.detail}</span>
                  </span>
                  <span className="shrink-0 text-[11px] text-ink-3">{ago(n.at)}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Popover>
  )
}

function AccountMenu() {
  const { user, logout, can } = useAuth()
  const navigate = useNavigate()
  if (!user) return null
  const initials = (user.full_name || user.email).split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((s) => s[0]!.toUpperCase()).join('')
  const item = 'flex w-full items-center gap-2.5 px-4 py-2 text-left text-[13px] text-ink-2 transition-colors hover:bg-wash hover:text-ink'
  return (
    <Popover label="Account menu" width="w-64"
      trigger={(open) => (
        <>
          <span className="inline-flex h-7 w-7 items-center justify-center rounded-full bg-ink font-mono text-[11px] text-paper">{initials}</span>
          <ChevronDown size={14} className={`hidden transition-transform duration-200 sm:block ${open ? 'rotate-180' : ''}`} />
        </>
      )}>
      {(close) => (
        <div className="py-1">
          <div className="border-b border-rule px-4 py-3">
            <div className="truncate text-sm font-medium text-ink">{user.full_name || user.email}</div>
            <div className="truncate text-[12px] text-ink-3">{user.email}</div>
            <div className="mt-1.5 inline-flex rounded-[3px] bg-wash px-1.5 font-mono text-[11px] uppercase tracking-wider text-ink-2">{user.role}</div>
          </div>
          <button className={item} onClick={() => { close(); navigate('/profile') }}><UserRound size={15} />Profile</button>
          <button className={item} onClick={() => { close(); navigate('/profile#api-keys') }}><KeyRound size={15} />API keys</button>
          {can('admin') && <button className={item} onClick={() => { close(); navigate('/admin') }}><ShieldCheck size={15} />Administration</button>}
          <div className="my-1 border-t border-rule" />
          <button className={item} onClick={() => { close(); logout(); navigate('/login') }}><LogOut size={15} />Sign out</button>
        </div>
      )}
    </Popover>
  )
}

export function TopNav() {
  const loc = useLocation()
  const [openAt, setOpenAt] = useState<string | null>(null)
  const open = openAt === loc.pathname // closes itself on navigation
  const setOpen = (fn: (o: boolean) => boolean) => setOpenAt(fn(open) ? loc.pathname : null)
  return (
    <header className="sticky top-0 z-30 border-b border-rule bg-[color-mix(in_srgb,var(--color-paper)_88%,transparent)] backdrop-blur-md">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded focus:bg-sheet focus:px-3 focus:py-2">Skip to content</a>
      <div className="mx-auto flex h-14 max-w-[1320px] items-center gap-6 px-4 md:px-6">
        <Link to="/" aria-label="NexusAI home" className="shrink-0 rounded-[var(--radius-md)]"><Logo /></Link>
        <nav aria-label="Primary" className="hidden flex-1 justify-center lg:flex">
          <ul className="flex items-center gap-7">
            {NAV.map((n) => (
              <li key={n.to}>
                <NavLink to={n.to} end={n.end} className={linkCls}>
                  {({ isActive }) => (<>{n.label}<Underline active={isActive} /></>)}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <div className="ml-auto flex items-center gap-1 lg:ml-0">
          <NavLink to="/about" className={(s) => `${linkCls(s)} mr-3 hidden sm:inline-flex`}>
            {({ isActive }) => (<>About Us<Underline active={isActive} /></>)}
          </NavLink>
          <Notifications />
          <AccountMenu />
          <button type="button" className="ml-1 inline-flex h-9 w-9 items-center justify-center rounded-[var(--radius-md)] text-ink-2 hover:bg-wash lg:hidden"
            aria-label={open ? 'Close menu' : 'Open menu'} aria-expanded={open} aria-controls="mobile-nav" onClick={() => setOpen((o) => !o)}>
            {open ? <X size={18} /> : <Menu size={18} />}
          </button>
        </div>
      </div>
      {open && (
        <nav id="mobile-nav" aria-label="Primary mobile" className="border-t border-rule bg-paper lg:hidden animate-fade-up">
          <ul className="mx-auto max-w-[1320px] px-4 py-2">
            {[...NAV, { to: '/about', label: 'About Us', end: false }].map((n) => (
              <li key={n.to}>
                <NavLink to={n.to} end={n.end} className={({ isActive }) => `flex items-center border-l-2 px-3 py-2.5 text-[15px] transition-colors ${isActive ? 'border-petrol text-ink' : 'border-transparent text-ink-2 hover:text-ink'}`}>
                  {n.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
      )}
    </header>
  )
}

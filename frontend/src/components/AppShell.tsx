import { useEffect, useState, type ReactNode } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { BrandMark } from './BrandMark'
import { ProfileAvatar } from './ProfileAvatar'
import { FinoLauncher } from './FinoLauncher'
import { TestModeBanner } from './TestModeBanner'
import { useAuth } from '../context/AuthContext'

interface NavItem {
  to: string
  label: string
  icon: ReactNode
}

const NAV_GROUPS: { label: string; items: NavItem[] }[] = [
  {
    label: 'Money',
    items: [
      { to: '/dashboard', label: 'Dashboard', icon: <path d="M3 3h7v9H3zM14 3h7v5h-7zM14 12h7v9h-7zM3 16h7v5H3z" /> },
      { to: '/import', label: 'Import', icon: <path d="M12 16V4M7 9l5-5 5 5M4 16v3a1 1 0 001 1h14a1 1 0 001-1v-3" /> },
      { to: '/forecast', label: 'Forecast', icon: <path d="M3 17l6-6 4 4 8-8M15 7h6v6" /> },
      {
        to: '/what-if',
        label: 'What-if',
        icon: (
          <>
            <path d="M4 6h8M16 6h4M4 12h2M10 12h10M4 18h10M18 18h2" />
            <circle cx="14" cy="6" r="2" />
            <circle cx="8" cy="12" r="2" />
            <circle cx="16" cy="18" r="2" />
          </>
        ),
      },
    ],
  },
  {
    label: 'Guidance',
    items: [
      {
        to: '/advice',
        label: 'Advice',
        icon: <path d="M10 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2zM19 15l1 2 2 1-2 1-1 2-1-2-2-1 2-1z" />,
      },
      { to: '/health', label: 'Health', icon: <path d="M3 12h4l2-5 4 10 2-5h6" /> },
      { to: '/scam-awareness', label: 'Scam safety', icon: <path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6zM9 12l2 2 4-4" /> },
    ],
  },
  {
    label: 'Learn',
    items: [
      { to: '/learn', label: 'Learn', icon: <path d="M12 6c-2-1.5-5-2-8-2v14c3 0 6 .5 8 2 2-1.5 5-2 8-2V4c-3 0-6 .5-8 2zM12 6v14" /> },
      { to: '/mutual-funds', label: 'Mutual funds', icon: <path d="M11 3a9 9 0 1010 10H11zM15 3.5V9h5.5A9 9 0 0015 3.5z" /> },
      { to: '/news', label: 'News', icon: <path d="M4 5h13v14H6a2 2 0 01-2-2zM17 9h3v8a2 2 0 01-2 2M8 9h5M8 13h5M8 16h3" /> },
    ],
  },
]

const COLLAPSED_KEY = 'fp-sidebar-collapsed'

function NavIcon({ children }: { children: ReactNode }) {
  return (
    <svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="flex-none"
      aria-hidden="true"
    >
      {children}
    </svg>
  )
}

interface SidebarNavProps {
  /** Distinguishes the drawer's sliding highlight from the desktop one — both can be mounted at once. */
  id: string
  collapsed?: boolean
  onNavigate?: () => void
}

function SidebarNav({ id, collapsed = false, onNavigate }: SidebarNavProps) {
  const { user } = useAuth()
  const { pathname } = useLocation()

  return (
    <>
      <NavLink to="/" className={`mb-8 flex h-[38px] items-center ${collapsed ? 'justify-center' : 'px-2'}`} onClick={onNavigate}>
        <BrandMark size={collapsed ? 34 : 38} iconOnly={collapsed} />
      </NavLink>

      <nav className="-mx-1 flex flex-1 flex-col gap-5 overflow-y-auto px-1">
        {NAV_GROUPS.map((group, groupIndex) => (
          <div key={group.label} className="flex flex-col gap-0.5">
            {collapsed ? (
              groupIndex > 0 && <div className="mx-auto mb-2 h-px w-6 bg-border" />
            ) : (
              <div className="mb-1.5 px-3 text-[11px] font-semibold tracking-[0.08em] text-muted uppercase">{group.label}</div>
            )}
            {group.items.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                onClick={onNavigate}
                title={collapsed ? item.label : undefined}
                aria-label={item.label}
                className={({ isActive }) =>
                  `group relative flex items-center gap-3 rounded-sm py-2.5 text-sm ${collapsed ? 'justify-center px-0' : 'px-3'} ${
                    isActive ? 'font-semibold text-white' : 'text-secondary hover:bg-hairline hover:text-heading'
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    {isActive && (
                      // One shared element per sidebar: it slides between
                      // items on navigation instead of blinking off and on.
                      <motion.span
                        layoutId={`${id}-active`}
                        layoutDependency={pathname}
                        className="absolute inset-0 rounded-sm bg-gradient-to-r from-primary to-mesh-violet shadow-[var(--shadow-primary)]"
                        transition={{ type: 'spring', stiffness: 420, damping: 36 }}
                      />
                    )}
                    <span className={`relative transition-transform duration-200 ${isActive ? '' : 'group-hover:scale-110'}`}>
                      <NavIcon>{item.icon}</NavIcon>
                    </span>
                    {!collapsed && <span className="relative truncate">{item.label}</span>}
                  </>
                )}
              </NavLink>
            ))}
          </div>
        ))}
      </nav>

      {user && (
        <NavLink
          to="/profile"
          onClick={onNavigate}
          title={collapsed ? user.name : undefined}
          className={({ isActive }) =>
            `mt-4 flex items-center gap-2.5 rounded-md border p-2 ${collapsed ? 'justify-center border-transparent' : ''} ${
              isActive
                ? 'border-primary-border bg-primary-soft text-heading'
                : `text-secondary hover:bg-hairline hover:text-heading ${collapsed ? '' : 'border-hairline'}`
            }`
          }
        >
          <ProfileAvatar user={user} size={32} />
          {!collapsed && (
            <>
              <span className="min-w-0 flex-1 truncate text-sm font-medium">{user.name}</span>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="flex-none text-muted">
                <path d="M9 18l6-6-6-6" />
              </svg>
            </>
          )}
        </NavLink>
      )}
    </>
  )
}

/**
 * Frosted left sidebar on desktop (md and up) that collapses to an
 * icon-only rail; below md it becomes a hamburger-triggered drawer so the
 * app stays usable down to a 360px viewport. The drawer reuses the exact
 * same nav markup, just repositioned. Page content is centred in a capped
 * column and its top-level sections animate in via `.page-stagger`
 * (index.css) whenever a route mounts.
 */
export function AppShell() {
  const { user } = useAuth()
  const isDemoActive = !!user && (user.is_demo || user.test_mode_enabled)
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(COLLAPSED_KEY) === '1'
    } catch {
      return false
    }
  })
  const location = useLocation()

  // Close the drawer automatically on navigation rather than relying on
  // every NavLink's onClick alone — covers back/forward too. A new page
  // also starts at its top, so the entrance animation is actually seen.
  useEffect(() => {
    setMobileNavOpen(false)
    window.scrollTo({ top: 0, behavior: 'instant' })
  }, [location.pathname])

  function toggleCollapsed() {
    setCollapsed((prev) => {
      const next = !prev
      try {
        localStorage.setItem(COLLAPSED_KEY, next ? '1' : '0')
      } catch {
        // Private mode / blocked storage: the choice just won't persist.
      }
      return next
    })
  }

  return (
    <div className="ambient flex min-h-screen flex-col bg-canvas">
      <TestModeBanner />

      {/* Subtle whole-shell tint while in demo mode, so a screenshot is
          never ambiguous even if the banner itself gets cropped out. */}
      <div className={`flex flex-1 flex-col md:flex-row ${isDemoActive ? 'bg-warning-soft' : ''}`}>
        {/* Mobile top bar — hidden on md+, where the persistent sidebar takes over. */}
        <div className="sticky top-0 z-30 flex items-center justify-between border-b border-hairline bg-card/80 px-4 py-3 backdrop-blur-xl md:hidden">
          <NavLink to="/">
            <BrandMark size={30} />
          </NavLink>
          <button
            onClick={() => setMobileNavOpen(true)}
            aria-label="Open menu"
            className="flex h-9 w-9 items-center justify-center rounded-lg text-secondary hover:bg-hairline"
          >
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <path d="M4 7h16M4 12h16M4 17h16" />
            </svg>
          </button>
        </div>

        <AnimatePresence>
          {mobileNavOpen && (
            <div className="fixed inset-0 z-50 md:hidden">
              <motion.button
                aria-label="Close menu"
                onClick={() => setMobileNavOpen(false)}
                className="absolute inset-0 bg-heading/30 backdrop-blur-[2px]"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.2 }}
              />
              <motion.aside
                className="absolute inset-y-0 left-0 flex w-[272px] max-w-[82vw] flex-col rounded-r-xl bg-card px-4 pt-7 pb-[calc(var(--disclaimer-bar-h)+3rem)] shadow-[var(--shadow-card-hover)]"
                initial={{ x: '-100%' }}
                animate={{ x: 0 }}
                exit={{ x: '-100%' }}
                transition={{ type: 'spring', stiffness: 380, damping: 38 }}
              >
                <SidebarNav id="drawer" onNavigate={() => setMobileNavOpen(false)} />
              </motion.aside>
            </div>
          )}
        </AnimatePresence>

        <aside
          className={`sticky top-0 z-20 hidden h-[calc(100vh-var(--disclaimer-bar-h))] flex-none flex-col border-r border-hairline bg-card/75 py-7 backdrop-blur-xl transition-[width,padding] duration-300 ease-out-expo md:flex ${
            collapsed ? 'w-[76px] px-3' : 'w-[248px] px-4'
          }`}
        >
          <SidebarNav id="sidebar" collapsed={collapsed} />

          <button
            onClick={toggleCollapsed}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-expanded={!collapsed}
            className="absolute top-9 -right-3 flex h-6 w-6 items-center justify-center rounded-full border border-border bg-card text-muted shadow-[var(--shadow-card-sm)] hover:border-primary-border hover:text-primary"
          >
            <svg
              width="12"
              height="12"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.5"
              strokeLinecap="round"
              strokeLinejoin="round"
              className={`transition-transform duration-300 ${collapsed ? 'rotate-180' : ''}`}
            >
              <path d="M15 18l-6-6 6-6" />
            </svg>
          </button>
        </aside>

        <main className="min-w-0 flex-1 px-4 pt-6 pb-16 sm:px-6 md:px-10 md:pt-10 md:pb-20 lg:px-12">
          <div className="page-stagger mx-auto w-full max-w-[1240px]">
            <Outlet />
          </div>
        </main>

        <FinoLauncher />
      </div>
    </div>
  )
}

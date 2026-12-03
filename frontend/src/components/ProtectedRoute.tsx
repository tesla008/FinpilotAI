import { useRef } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { ConnectingScreen } from './ConnectingScreen'

/** Unauthenticated users land on sign-in and return to where they were
 * headed afterward. The loading check matters: without it, a page refresh
 * on a protected route would flash the sign-in screen for a moment while
 * the session check is still in flight. */
export function ProtectedRoute() {
  const { user, loading } = useAuth()
  const location = useLocation()
  // This guard stays mounted across a sign-out, so a ref tells "this visitor was
  // never signed in" (send them back to the page they asked for after signing
  // in) from "they just signed out" (start fresh at the dashboard instead of
  // dropping them back on the page they were last looking at).
  const wasSignedIn = useRef(false)
  if (user) wasSignedIn.current = true

  if (loading) return <ConnectingScreen />

  if (!user) {
    return <Navigate to="/sign-in" replace state={wasSignedIn.current ? undefined : { from: location.pathname }} />
  }

  return <Outlet />
}

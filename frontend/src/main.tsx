import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import './index.css'
import App from './App.tsx'
import { wakeBackend } from './lib/api'

// Start waking the backend (Render's free tier sleeps when idle) the moment
// the page opens, so it's usually up before the visitor clicks anything.
void wakeBackend()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
)

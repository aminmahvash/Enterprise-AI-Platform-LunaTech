import { useState } from 'react'
import ChatPage from './components/ChatPage.jsx'

export default function App() {
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => window.matchMedia('(max-width: 760px)').matches)

  return (
    <main className="app-shell">
      <ChatPage sidebarCollapsed={sidebarCollapsed} onToggleSidebar={() => setSidebarCollapsed(value => !value)} />
    </main>
  )
}

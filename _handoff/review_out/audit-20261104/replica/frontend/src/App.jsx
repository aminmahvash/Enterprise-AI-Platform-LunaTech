import { useState } from 'react'
import ChatPage from './components/ChatPage.jsx'

export default function App() {
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)

  return (
    <div className="app-shell">
      <header className="app-header-bar">
        <div className="header-brand">
          <span className="brand-logo">◈</span>
          <div>
            <h1>دستیار CRM لوناتک</h1>
            <p className="subtitle">پنل کاربری فارسی · چت مستند با فیلتر واقعی و منابع قابل‌پیگیری</p>
          </div>
        </div>
        <div className="header-status">
          <span className="header-pill"><span className="dot ok"></span> سامانه آنلاین</span>
        </div>
      </header>

      <div className="app-body">
        <main className="app-content">
          <ChatPage
            sidebarCollapsed={sidebarCollapsed}
            onToggleSidebar={() => setSidebarCollapsed((v) => !v)}
          />
        </main>
      </div>
    </div>
  )
}

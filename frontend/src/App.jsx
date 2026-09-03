import { useState } from 'react'
import AppSidebar from './components/AppSidebar.jsx'
import ChatPage from './components/ChatPage.jsx'
import PlaceholderPage from './components/PlaceholderPage.jsx'

const PLACEHOLDERS = {
  dashboard: { title: 'داشبورد تحلیلی', icon: '📊' },
  contracts: { title: 'تحلیل قرارداد و رسید', icon: '📄' },
  churn: { title: 'مشتریان در معرض ریزش', icon: '⚠️' },
  answer: { title: 'پیشنهاد اقدام بعدی', icon: '🎯' },
  message: { title: 'پیش‌نویس و تحلیل پیام', icon: '✉️' },
  sales: { title: 'تحلیل فروش', icon: '📈' },
  audit: { title: 'ثبت فعالیت‌ها / Audit Log', icon: '🛡️' },
  guide: { title: 'راهنمای CRM Dynamics', icon: '📚' },
}

export default function App() {
  const [page, setPage] = useState('chat')
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)

  return (
    <div className="app-shell">
      <header className="app-header-bar">
        <div className="header-brand">
          <span className="brand-logo">◈</span>
          <div>
            <h1>پنل کنترل هوش مصنوعی سازمانی</h1>
            <p className="subtitle">Enterprise AI Control Panel · SQL → ChromaDB → RAG</p>
          </div>
        </div>
        <div className="header-status">
          <span className="header-pill"><span className="dot ok"></span> سامانه آنلاین</span>
        </div>
      </header>

      <div className="app-body">
        <AppSidebar
          active={page}
          onNavigate={setPage}
          collapsed={sidebarCollapsed}
          onToggleCollapse={() => setSidebarCollapsed((v) => !v)}
        />

        <main className="app-content">
          {page === 'chat' ? (
            <ChatPage />
          ) : (
            <PlaceholderPage {...PLACEHOLDERS[page]} />
          )}
        </main>
      </div>
    </div>
  )
}

export default function AppSidebar({
  catalogAdmin,
  collapsed, onToggleCollapse,
  sessions, activeSessionId, onNewChat, onSwitchChat, onDeleteChat,
  detailTab, onOpenDetail,
}) {
  return (
    <aside className={`app-sidebar ${collapsed ? 'collapsed' : ''}`} aria-label="نوار کناری">
      <div className="sidebar-top">
        <span className="sidebar-brand">{collapsed ? 'AI' : 'دستیار CRM لوناتک'}</span>
        <button className="sidebar-toggle" onClick={onToggleCollapse} title={collapsed ? 'بازکردن منو' : 'بستن منو'}>
          {collapsed ? '»' : '«'}
        </button>
      </div>

      {!collapsed && (
        <>
          <button type="button" className="new-chat-full" onClick={onNewChat}>+ گفت‌وگوی جدید</button>

          <h3 className="sidebar-group-title">تاریخچه</h3>
          <ul className="history-list">
            {sessions.map((s) => (
              <li key={s.id} className={`history-item ${s.id === activeSessionId ? 'active' : ''}`}>
                <button
                  type="button"
                  className="history-btn"
                  onClick={() => onSwitchChat(s.id)}
                  title={s.title}
                >
                  <span className="history-title">{s.title}</span>
                  <span className="history-count">{(s.messages || []).filter((m) => m.role === 'user').length} سؤال</span>
                </button>
                {sessions.length > 1 && (
                  <button
                    type="button"
                    className="icon-btn danger"
                    title="حذف گفت‌وگو"
                    onClick={() => onDeleteChat(s.id)}
                  >
                    ×
                  </button>
                )}
              </li>
            ))}
          </ul>

          <h3 className="sidebar-group-title">دستیار CRM</h3>
          <nav className="sidebar-nav">
            {catalogAdmin && <button className="sidebar-item" type="button" onClick={() => onOpenDetail('catalog')}>کاتالوگ · ادمین</button>}
            <ul>
              <li>
                <button
                  type="button"
                  className={`sidebar-item ${detailTab === 'files' ? 'active' : ''}`}
                  onClick={() => onOpenDetail('files')}
                >
                  <span className="sidebar-icon">📁</span>
                  <span className="sidebar-label">فایل‌ها</span>
                </button>
              </li>
              <li>
                <button
                  type="button"
                  className={`sidebar-item ${detailTab === 'kb' ? 'active' : ''}`}
                  onClick={() => onOpenDetail('kb')}
                >
                  <span className="sidebar-icon">📚</span>
                  <span className="sidebar-label">پایگاه دانش</span>
                </button>
              </li>
              <li>
                <button
                  type="button"
                  className={`sidebar-item ${detailTab === 'model' ? 'active' : ''}`}
                  onClick={() => onOpenDetail('model')}
                >
                  <span className="sidebar-icon">⚙️</span>
                  <span className="sidebar-label">تنظیمات مدل</span>
                </button>
              </li>
              <li>
                <button
                  type="button"
                  className={`sidebar-item ${detailTab === 'filters' ? 'active' : ''}`}
                  onClick={() => onOpenDetail('filters')}
                >
                  <span className="sidebar-icon">🗓</span>
                  <span className="sidebar-label">فیلترها</span>
                </button>
              </li>
              <li>
                <button
                  type="button"
                  className={`sidebar-item ${detailTab === 'env' ? 'active' : ''}`}
                  onClick={() => onOpenDetail('env')}
                >
                  <span className="sidebar-icon">🖥️</span>
                  <span className="sidebar-label">اطلاعات محیط</span>
                </button>
              </li>
            </ul>
          </nav>
        </>
      )}
    </aside>
  )
}

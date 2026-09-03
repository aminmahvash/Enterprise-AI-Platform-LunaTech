const MENU = [
  {
    group: 'هوش مصنوعی',
    items: [
      { id: 'chat', icon: '💬', label: 'گفت‌وگو با AI', ready: true },
      { id: 'dashboard', icon: '📊', label: 'داشبورد تحلیلی', ready: false },
      { id: 'contracts', icon: '📄', label: 'تحلیل قرارداد و رسید', ready: false },
      { id: 'churn', icon: '⚠️', label: 'مشتریان در معرض ریزش', ready: false },
      { id: 'answer', icon: '🎯', label: 'پیشنهاد اقدام بعدی', ready: false },
      { id: 'message', icon: '✉️', label: 'پیش‌نویس و تحلیل پیام', ready: false },
      { id: 'sales', icon: '📈', label: 'تحلیل فروش', ready: false },
    ],
  },
  {
    group: 'مدیریت',
    items: [
      { id: 'audit', icon: '🛡️', label: 'ثبت فعالیت‌ها / Audit Log', ready: false },
      { id: 'guide', icon: '📚', label: 'راهنمای CRM Dynamics', ready: false },
    ],
  },
]

export default function AppSidebar({ active, onNavigate, collapsed, onToggleCollapse }) {
  return (
    <aside className={`app-sidebar ${collapsed ? 'collapsed' : ''}`}>
      <div className="sidebar-top">
        <span className="sidebar-brand">{collapsed ? 'AI' : 'پنل هوش مصنوعی سازمانی'}</span>
        <button className="sidebar-toggle" onClick={onToggleCollapse} title={collapsed ? 'بازکردن منو' : 'بستن منو'}>
          {collapsed ? '»' : '«'}
        </button>
      </div>

      {!collapsed && (
        <nav className="sidebar-nav">
          {MENU.map((group) => (
            <div className="sidebar-group" key={group.group}>
              <h3 className="sidebar-group-title">{group.group}</h3>
              <ul>
                {group.items.map((item) => (
                  <li key={item.id}>
                    <button
                      className={`sidebar-item ${active === item.id ? 'active' : ''}`}
                      onClick={() => onNavigate(item.id)}
                      title={item.ready ? item.label : 'این قابلیت در فاز بعدی فعال خواهد شد.'}
                    >
                      <span className="sidebar-icon">{item.icon}</span>
                      <span className="sidebar-label">{item.label}</span>
                      {!item.ready && <span className="soon-badge">به‌زودی</span>}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
      )}
    </aside>
  )
}

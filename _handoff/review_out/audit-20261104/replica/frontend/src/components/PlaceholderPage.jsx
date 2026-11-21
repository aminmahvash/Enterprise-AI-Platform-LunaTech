export default function PlaceholderPage({ title, icon = '🚧' }) {
  return (
    <div className="placeholder-page">
      <div className="placeholder-card">
        <div className="placeholder-icon">{icon}</div>
        <h2>{title}</h2>
        <p>این قابلیت در فاز بعدی فعال خواهد شد.</p>
        <span className="placeholder-note">به‌زودی در این پنل قرار می‌گیرد.</span>
      </div>
    </div>
  )
}

export default function OwnerModelPanel({ choices = [], provider, model, notice, onChange }) {
  const value = choices.findIndex(p => p.provider === provider && p.id === model)
  return <div className="detail-section">
    <h3>انتخاب مدل موجود</h3>
    <label htmlFor="owner-model">مدل پرس‌وجوی داده</label>
    <p>انتخاب مدل مربوط به پرس‌وجوی داده است؛ گفتگوی عمومی فعلاً با Groq پاسخ می‌گیرد.</p>
    <select id="owner-model" value={value} onChange={e => {
      const choice = choices[Number(e.target.value)]
      if (choice?.available) onChange(choice.provider, choice.id)
    }}>
      {value < 0 && <option value={-1} disabled>مدل معتبر انتخاب کنید</option>}
      {choices.map((p, i) => <option key={`${p.provider}:${p.id}`} value={i} disabled={!p.available}>
        {p.display || p.provider + ' · ' + (p.model || p.id)} · {p.provider === "local" ? "لوکال" : "ابری"}
      </option>)}
    </select>
    {choices.some(choice => !choice.available) && <ul className="demo-unavailable-models">
      {choices.filter(choice => !choice.available).map(choice => <li key={choice.provider + ':' + choice.id}>
        <bdi>{choice.display || choice.model || choice.id}</bdi> · {choice.reason || 'سرویس یا مجوز این مدل در دسترس نیست.'}
      </li>)}
    </ul>}
    {notice && <p role="status">{notice}</p>}
    <p>انتخاب صریح است؛ خطای مدل باعث تعویض پنهان مدل نمی‌شود. مدل محلی فقط اگر از قبل نصب و سرویس آن متصل باشد نمایش داده می‌شود.</p>
    <p>نام واقعی مشتری، متن رکورد و اطلاعات حساس وارد سؤال آزاد نکنید. در مسیر SQL، نتیجه CRM و تاریخچه به مدل انتخاب‌شده ارسال نمی‌شوند.</p>
  </div>
}

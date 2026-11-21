import { dateFilterLabel } from '../hooks/useChat.js'

// Wire rule (frozen contract v1.1.0 + implemented backend code): the panel
// sends ONLY date_filter presets (7d|30d|90d|365d|all). time_filter (custom
// start/end, field) is schema-valid but dropped in backend/app/api/chat.py,
// so enabling it would fake filtering. Custom range + field stay disabled
// with the reason until the backend wires time_filter into chat_service.
const SUPPORTED = [
  { value: 'all', title: 'بدون محدودیت زمانی (در محدودهٔ مجاز سامانه)' },
  { value: '7d', title: '۷ روز اخیر' },
  { value: '30d', title: '۳۰ روز اخیر' },
  { value: '90d', title: '۹۰ روز اخیر' },
  { value: '365d', title: '۳۶۵ روز اخیر' },
]

const REQUESTED_UNSUPPORTED = [
  { value: 'today', title: 'امروز', reason: 'پریست today در قرارداد نیست (نزدیک‌ترین: 7d)؛ نیازمند backend.' },
  { value: 'month', title: 'ماه جاری', reason: 'پریست month در قرارداد نیست؛ نیازمند backend.' },
  { value: 'custom', title: 'بازهٔ سفارشی (از تاریخ تا تاریخ)', reason: 'اسکیما time_filter را می‌پذیرد ولی api/chat.py آن را به سرویس نمی‌رساند؛ بازهٔ سفارشی فعلاً اعمال نمی‌شود. نیازمند backend.' },
]

// Date kinds from the contract mapping. The server picks the applicable one
// per entity; the panel never sends field codes and shows Persian labels only
// (no table/column names, no mapping internals). Selection stays disabled
// until the backend wires the structured field through.
const DATE_FIELDS = [
  { value: 'created_on', title: 'تاریخ ایجاد رکورد', entities: 'تسک و تیکت' },
  { value: 'scheduled_end', title: 'سررسید تسک', entities: 'تسک' },
  { value: 'modified_on', title: 'تاریخ آخرین تغییر', entities: 'تیکت' },
]

export default function FilterPanel({ dateFilter, onChange, fileCount }) {
  const active = dateFilter || 'all'
  return (
    <div className="detail-section">
      <h3 className="detail-title">فیلتر زمان (واقعی، سمت سرور)</h3>
      <p className="detail-note">
        فیلتر به هر دو مسیر <span className="ltr">ask</span> و <span className="ltr">stream</span> ارسال می‌شود.
        مرز روزها <span className="ltr">Asia/Tehran</span> و بازه نیم‌باز است (روز پایانی کامل لحاظ می‌شود).
      </p>
      <div className="radio-group" role="radiogroup" aria-label="بازه زمانی">
        {SUPPORTED.map((o) => (
          <label key={o.value} className={`radio-row ${active === o.value ? 'checked' : ''}`}>
            <input
              type="radio"
              name="date-filter"
              value={o.value}
              checked={active === o.value}
              onChange={() => onChange(o.value)}
            />
            <span>{o.title}</span>
          </label>
        ))}
      </div>

      <h4 className="detail-subtitle">نوع تاریخ (انتخاب با سرور)</h4>
      <p className="detail-note">
        نوع تاریخ را سرور بر اساس موجودیت سؤال انتخاب می‌کند؛ انتخاب دستی تا
        وقتی فیلد ساختاریافته به سرویس برسد غیرفعال است.
        انتقال تاریخ در API میلادی <span className="ltr">ISO 8601</span> در منطقهٔ <span className="ltr">Asia/Tehran</span> است؛
        روز پایانی کامل لحاظ می‌شود (نیم‌باز <span className="ltr">[start, end)</span>).
      </p>
      <ul className="fixed-list">
        {DATE_FIELDS.map((f) => (
          <li key={f.value} className="disabled">
            {f.title} ({f.entities}) — غیرفعال
          </li>
        ))}
        <li className="disabled">تاریخ سند / آپلود فایل — چانک‌های فایل metadata تاریخ ندارند (وضعیت unsupported سمت سرور)</li>
      </ul>
      {(fileCount > 0) && (
        <p className="warn-note">
          توجه: {fileCount} فایل متنی انتخاب شده است؛ فیلتر زمان روی بازیابی فایل اعمال نمی‌شود
          (محدودیت backend) و پاسخ ممکن است خارج از بازه باشد. این محدودیت پنهان نیست.
        </p>
      )}

      <h4 className="detail-subtitle">بازه‌های درخواستی (غیرفعال)</h4>
      {REQUESTED_UNSUPPORTED.map((o) => (
        <div key={o.value} className="disabled-option" title={o.reason}>
          <span className="disabled-title">{o.title} — غیرفعال</span>
          <span className="disabled-reason">{o.reason}</span>
        </div>
      ))}

      <h4 className="detail-subtitle">قواعد تعارض و پیگیری (مطابق قرارداد منجمد)</h4>
      <ul className="rules-list">
        <li>سؤال پیگیری همان فیلتر فعال را حفظ می‌کند (فیلتر در session سرور می‌ماند).</li>
        <li>فیلتر صریح UI اولویت دارد؛ با قید زمانی متن، اشتراک دو بازه محاسبه می‌شود.</li>
        <li>اشتراک تهی متن/UI از نبود رکورد جداست؛ علت از <span className="ltr">meta.reason</span> همان پاسخ خوانده می‌شود، نه حدس UI.</li>
        <li>هر پاسخ، snapshot فیلتر زمان ارسال خودش را دارد؛ تغییر فیلتر، برچسب پاسخ‌های قبلی را عوض نمی‌کند.</li>
        <li>ارجاع «مورد دوم» به ترتیب نتیجهٔ همان پاسخ متکی است؛ frontend فهرست تازه حدس نمی‌زند.</li>
      </ul>
      <p className="detail-note">
        فیلتر فعال: <strong>{dateFilterLabel(active)}</strong>
      </p>
    </div>
  )
}

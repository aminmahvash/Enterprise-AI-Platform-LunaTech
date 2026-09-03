import { useRef } from 'react'

const ACCEPT = '.pdf,.txt,.docx,.csv,.xlsx,.xls'

export default function UploadBox({ onUpload, busy }) {
  const inputRef = useRef(null)

  const handleChange = (e) => {
    const file = e.target.files?.[0]
    if (file) onUpload(file)
    e.target.value = ''
  }

  return (
    <div
      className="upload-box"
      onClick={() => !busy && inputRef.current?.click()}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault()
        const file = e.dataTransfer.files?.[0]
        if (file && !busy) onUpload(file)
      }}
      role="button"
    >
      <input
        ref={inputRef}
        type="file"
        accept={ACCEPT}
        hidden
        onChange={handleChange}
      />
      <div className="upload-icon">⬆</div>
      <p className="upload-title">{busy ? 'در حال آپلود و پردازش…' : 'فایل خود را اینجا بکشید یا کلیک کنید'}</p>
      <p className="upload-hint">فرمت‌های مجاز: PDF ، Word ، Excel ، CSV ، TXT</p>
    </div>
  )
}

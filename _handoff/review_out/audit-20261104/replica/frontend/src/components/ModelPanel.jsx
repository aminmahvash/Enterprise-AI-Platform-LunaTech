import { useEffect, useState } from 'react'
import { applyChatProfile } from '../utils/modelSelection.js'
import {
  listConnectionProfiles,
  createConnectionProfile,
  updateConnectionProfile,
  deleteConnectionProfile,
  selectConnectionProfile,
  testConnectionProfile,
  recordCloudConsent,
} from '../services/api'

const PROVIDER_METADATA = {
  local: {
    label: 'محلی / Ollama',
    defaultModel: 'qwen2.5:14b',
    defaultBaseUrl: 'http://127.0.0.1:11434',
    suggestedModels: ['qwen2.5:14b', 'qwen2.5:7b', 'llama3.1:8b', 'mistral:7b'],
    hasBaseUrl: true,
    requiresKey: false,
    baseUrlHint: 'آدرس تأییدشده پیش‌فرض: http://127.0.0.1:11434',
  },
  openai: {
    label: 'OpenAI',
    defaultModel: 'gpt-4o',
    suggestedModels: ['gpt-4o', 'gpt-4o-mini', 'o1-mini', 'gpt-4-turbo'],
    hasBaseUrl: false,
    requiresKey: true,
    baseUrlHint: 'آدرس رسمی در backend تنظیم شده است (نیازی به ورود Base URL نیست).',
  },
  anthropic: {
    label: 'Anthropic / Claude',
    defaultModel: 'claude-3-5-sonnet-20241022',
    suggestedModels: ['claude-3-5-sonnet-20241022', 'claude-3-5-haiku-20241022', 'claude-3-opus-20240229'],
    hasBaseUrl: false,
    requiresKey: true,
    baseUrlHint: 'آدرس رسمی Messages API در backend تنظیم شده است.',
  },
  gemini: {
    label: 'Google / Gemini',
    defaultModel: 'gemini-1.5-flash',
    suggestedModels: ['gemini-1.5-flash', 'gemini-1.5-pro', 'gemini-2.0-flash-exp'],
    hasBaseUrl: false,
    requiresKey: true,
    baseUrlHint: 'آدرس رسمی Generative Language API در backend تنظیم شده است.',
  },
  custom: {
    label: 'Custom / OpenAI-compatible',
    defaultModel: 'gpt-4o',
    defaultBaseUrl: 'https://api.groq.com/openai/v1',
    suggestedModels: ['gpt-4o', 'llama-3.3-70b-versatile', 'llama-3.1-70b', 'qwen-2.5-72b'],
    hasBaseUrl: true,
    requiresKey: false,
    baseUrlHint: 'فقط endpointهای سازگار با OpenAI. مثال: https://api.groq.com/openai/v1 یا http://localhost:8000/v1 (مسیر /v1 خودکار تنظیم می‌شود).',
  },
}

export default function ModelPanel({
  providerMode,
  onProviderModeChange,
  model,
  onModelChange,
  onConnectionSaved,
  onActivateConnection,
}) {
  const [profiles, setProfiles] = useState([])
  const [activeProfileId, setActiveProfileId] = useState('')
  const [consentGiven, setConsentGiven] = useState(false)
  const [loading, setLoading] = useState(true)
  const [errorMsg, setErrorMsg] = useState('')
  const [noticeMsg, setNoticeMsg] = useState('')

  // Form state
  const [isEditing, setIsEditing] = useState(false)
  const [editingId, setEditingId] = useState(null)
  const [formName, setFormName] = useState('')
  const [formProvider, setFormProvider] = useState('local')
  const [formModel, setFormModel] = useState('qwen2.5:14b')
  const [formApiKey, setFormApiKey] = useState('')
  const [formBaseUrl, setFormBaseUrl] = useState('')
  const [showApiKey, setShowApiKey] = useState(false)
  const [formEnabled, setFormEnabled] = useState(true)
  const [keyPresentInEditing, setKeyPresentInEditing] = useState(false)

  // Test connection state
  const [testState, setTestState] = useState({ testing: false, status: '', message: '', latency: null })

  // Consent dialog state
  const [showConsentModal, setShowConsentModal] = useState(false)
  const [pendingSelectProfile, setPendingSelectProfile] = useState(null)
  const [consentAgreed, setConsentAgreed] = useState(false)
  const [submittingConsent, setSubmittingConsent] = useState(false)

  const loadProfiles = async () => {
    setLoading(true)
    setErrorMsg('')
    try {
      const data = await listConnectionProfiles()
      setProfiles(data.profiles || [])
      setActiveProfileId(data.active_profile_id || '')
      setConsentGiven(Boolean(data.consent_given))
    } catch (err) {
      setErrorMsg(err.message || 'خطا در بارگذاری فهرست اتصالات مدل.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadProfiles()
  }, [])

  const startCreate = () => {
    setEditingId(null)
    setFormName('اتصال ابری جدید')
    setFormProvider('openai')
    setFormModel(PROVIDER_METADATA.openai.defaultModel)
    setFormApiKey('')
    setFormBaseUrl('')
    setFormEnabled(true)
    setKeyPresentInEditing(false)
    setShowApiKey(false)
    setTestState({ testing: false, status: '', message: '', latency: null })
    setIsEditing(true)
  }

  const startEdit = (p) => {
    setEditingId(p.id)
    setFormName(p.name || '')
    setFormProvider(p.provider || 'local')
    setFormModel(p.model || '')
    setFormApiKey('')
    setFormBaseUrl(p.base_url || '')
    setFormEnabled(Boolean(p.enabled))
    setKeyPresentInEditing(Boolean(p.key_present))
    setShowApiKey(false)
    setTestState({ testing: false, status: '', message: '', latency: null })
    setIsEditing(true)
  }

  const cancelEdit = () => {
    setIsEditing(false)
    setEditingId(null)
    setTestState({ testing: false, status: '', message: '', latency: null })
  }

  const handleProviderSelect = (prov) => {
    setFormProvider(prov)
    const meta = PROVIDER_METADATA[prov] || PROVIDER_METADATA.local
    if (!formModel || Object.values(PROVIDER_METADATA).some((m) => m.defaultModel === formModel)) {
      setFormModel(meta.defaultModel)
    }
    if (meta.hasBaseUrl && meta.defaultBaseUrl && !formBaseUrl) {
      setFormBaseUrl(meta.defaultBaseUrl)
    }
    setTestState({ testing: false, status: '', message: '', latency: null })
  }

  const runTestConnection = async () => {
    setTestState({ testing: true, status: 'testing', message: 'در حال ارسال پیام آزمون مصنوعی… (حداکثر ۱۵ ثانیه)', latency: null })
    try {
      const payload = {
        id: editingId || undefined,
        provider: formProvider,
        model: formModel,
        base_url: PROVIDER_METADATA[formProvider]?.hasBaseUrl ? formBaseUrl : undefined,
        api_key: formApiKey || undefined,
      }
      const res = await testConnectionProfile(payload)
      setTestState({
        testing: false,
        status: 'ok',
        message: `${res.message || 'اتصال موفقیت‌آمیز بود.'} (زمان پاسخ: ${res.latency_ms ?? '-'}ms)`,
        latency: res.latency_ms,
      })
    } catch (err) {
      setTestState({
        testing: false,
        status: 'error',
        message: err.message || 'برقراری ارتباط با ارائه‌دهنده ناموفق بود.',
        latency: null,
      })
    }
  }

  const handleSaveProfile = async (e) => {
    e.preventDefault()
    setErrorMsg('')
    setNoticeMsg('')

    // Basic client checks
    if (!formModel.trim()) {
      setErrorMsg('وارد کردن نام دقیق مدل الزامی است.')
      return
    }

    const payload = {
      name: formName.trim(),
      provider: formProvider,
      model: formModel.trim(),
      base_url: PROVIDER_METADATA[formProvider]?.hasBaseUrl ? formBaseUrl.trim() : undefined,
      api_key: formApiKey ? formApiKey.trim() : undefined,
      enabled: formEnabled,
    }

    try {
      let res
      if (editingId) {
        res = await updateConnectionProfile(editingId, payload)
        setNoticeMsg('تغییرات پروفایل با موفقیت در مخزن امن ذخیره شد.')
      } else {
        res = await createConnectionProfile(payload)
        setNoticeMsg('پروفایل اتصال جدید با موفقیت ایجاد و ذخیره شد.')
      }
      setProfiles(res.profiles || [])
      setActiveProfileId(res.active_profile_id || activeProfileId)
      setIsEditing(false)
      setEditingId(null)
      await onConnectionSaved?.()
    } catch (err) {
      setErrorMsg(err.message || 'ذخیرهٔ پروفایل اتصال ناموفق بود.')
    }
  }

  const handleDeleteProfile = async (profileId, profileName) => {
    if (!window.confirm(`آیا از حذف پروفایل «${profileName}» اطمینان دارید؟`)) return
    setErrorMsg('')
    setNoticeMsg('')
    try {
      const res = await deleteConnectionProfile(profileId)
      setProfiles(res.profiles || [])
      setActiveProfileId(res.active_profile_id || '')
      setNoticeMsg(`پروفایل «${profileName}» با موفقیت حذف شد.`)
      await onConnectionSaved?.()
    } catch (err) {
      setErrorMsg(err.message || 'حذف پروفایل اتصال ناموفق بود.')
    }
  }

  const handleSelectForChat = async (prof) => {
    setErrorMsg('')
    setNoticeMsg('')

    // Transparency check for cloud / custom providers
    const isCloud = prof.provider !== 'local'
    if (isCloud && !consentGiven) {
      setPendingSelectProfile(prof)
      setConsentAgreed(false)
      setShowConsentModal(true)
      return
    }

    await applyActiveProfile(prof)
  }

  const applyActiveProfile = async (prof) => {
    try {
      const res = await applyChatProfile(prof, activeProfileId, selectConnectionProfile,
        { onActivateConnection, onProviderModeChange, onModelChange })
      if (res) setProfiles(res.profiles || [])
      setActiveProfileId(prof.id)
      setNoticeMsg(`اتصال «${prof.name}» (${prof.provider} · ${prof.model}) به‌عنوان مدل فعال گفتگو انتخاب شد.`)

      await onConnectionSaved?.()
    } catch (err) {
      setErrorMsg(err.message || 'انتخاب پروفایل برای گفتگو ناموفق بود.')
    }
  }

  const handleConfirmConsent = async () => {
    if (!consentAgreed) {
      setErrorMsg('برای ادامه، تأیید صریح شرایط ارسال الزامی است.')
      return
    }
    setSubmittingConsent(true)
    setErrorMsg('')
    try {
      await recordCloudConsent(true)
      setConsentGiven(true)
      setShowConsentModal(false)
      if (pendingSelectProfile) {
        await applyActiveProfile(pendingSelectProfile)
        setPendingSelectProfile(null)
      }
    } catch (err) {
      setErrorMsg(err.message || 'ثبت تأیید شفافیت ناموفق بود.')
    } finally {
      setSubmittingConsent(false)
    }
  }

  const activeProfile = profiles.find((p) => p.id === activeProfileId) || profiles[0]

  return (
    <div className="detail-section model-connection-panel" style={{ direction: 'rtl' }}>
      <h3 className="detail-title">تنظیمات اتصال مدل</h3>
      <p className="detail-note" style={{ margin: '0 0 10px 0' }}>
        پیکربندی کلید API و اتصال به مدل‌های ابری و محلی (بدون نیاز به ویرایش کد یا فایل <span className="ltr">.env</span>).
        کلیدهای محرمانه با Windows DPAPI در حافظهٔ سمت سرور رمزگذاری شده و هرگز به مرورگر بازگردانده نمی‌شوند.
      </p>

      {/* Active Selection Banner */}
      {activeProfile && (
        <div
          style={{
            background: 'var(--surface-soft, #f8fafc)',
            border: '1px solid var(--border, #cbd5e1)',
            borderRadius: '8px',
            padding: '10px 14px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            marginBottom: '12px',
          }}
        >
          <div>
            <span style={{ fontSize: '12px', color: 'var(--muted, #64748b)', display: 'block' }}>اتصال فعال برای گفتگوهای بعدی:</span>
            <strong style={{ fontSize: '14px' }}>
              {activeProfile.name} ({PROVIDER_METADATA[activeProfile.provider]?.label || activeProfile.provider})
            </strong>
            <span className="ltr" style={{ marginRight: '8px', fontSize: '13px', color: '#0369a1', fontWeight: 600 }}>
              {activeProfile.model}
            </span>
          </div>
          <button type="button" className="btn btn-primary" onClick={() => handleSelectForChat(activeProfile)}>
            استفاده در این گفتگو
          </button>
        </div>
      )}

      {noticeMsg && (
        <p role="status" className="detail-note" style={{ color: '#15803d', background: '#f0fdf4', padding: '6px 10px', borderRadius: '6px', border: '1px solid #bbf7d0' }}>
          {noticeMsg}
        </p>
      )}
      {errorMsg && (
        <p role="alert" className="error-note" style={{ color: '#b91c1c', background: '#fef2f2', padding: '6px 10px', borderRadius: '6px', border: '1px solid #fecaca' }}>
          {errorMsg}
        </p>
      )}

      {/* Profiles List */}
      {!isEditing && (
        <div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
            <h4 style={{ margin: 0, fontSize: '13px' }}>پروفایل‌های اتصال ثبت‌شده</h4>
            <button type="button" className="btn btn-secondary" onClick={startCreate} style={{ fontSize: '12px', padding: '4px 10px' }}>
              + افزودن اتصال جدید
            </button>
          </div>

          {loading ? (
            <p className="detail-note">در حال دریافت اتصالات…</p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              {profiles.map((p) => {
                const isActive = p.id === activeProfileId
                const meta = PROVIDER_METADATA[p.provider] || PROVIDER_METADATA.local
                return (
                  <div
                    key={p.id}
                    style={{
                      border: isActive ? '2px solid #3b82f6' : '1px solid var(--border, #e2e8f0)',
                      borderRadius: '8px',
                      padding: '10px 12px',
                      background: isActive ? '#f0f9ff' : '#ffffff',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: '6px',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                        <strong>{p.name}</strong>
                        <span
                          style={{
                            fontSize: '11px',
                            background: '#e2e8f0',
                            padding: '2px 8px',
                            borderRadius: '4px',
                            color: '#334155',
                          }}
                        >
                          {meta.label}
                        </span>
                        {isActive && (
                          <span style={{ fontSize: '11px', background: '#3b82f6', color: '#fff', padding: '2px 8px', borderRadius: '4px' }}>
                            مدل فعال
                          </span>
                        )}
                      </div>
                      <div style={{ display: 'flex', gap: '6px' }}>
                        {!isActive && (
                          <button
                            type="button"
                            className="btn btn-primary"
                            style={{ fontSize: '11px', padding: '3px 8px' }}
                            onClick={() => handleSelectForChat(p)}
                          >
                            انتخاب برای گفتگو
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn btn-secondary"
                          style={{ fontSize: '11px', padding: '3px 8px' }}
                          onClick={() => startEdit(p)}
                        >
                          ویرایش
                        </button>
                        {!p.is_default && (
                          <button
                            type="button"
                            className="btn btn-danger-sm"
                            style={{ fontSize: '11px', padding: '3px 8px' }}
                            onClick={() => handleDeleteProfile(p.id, p.name)}
                          >
                            حذف
                          </button>
                        )}
                      </div>
                    </div>

                    <div style={{ fontSize: '12px', color: '#475569', display: 'flex', flexWrap: 'wrap', gap: '12px' }}>
                      <span>
                        نام مدل: <strong className="ltr">{p.model}</strong>
                      </span>
                      {meta.hasBaseUrl && p.base_url && (
                        <span>
                          Base URL: <span className="ltr">{p.base_url}</span>
                        </span>
                      )}
                      <span>
                        وضعیت کلید:{' '}
                        {p.key_present ? (
                          <span style={{ color: '#16a34a' }}>✓ ثبت‌شده ({p.key_masked || '••••••••'})</span>
                        ) : p.provider === 'local' ? (
                          <span style={{ color: '#64748b' }}>بی‌نیاز از کلید</span>
                        ) : (
                          <span style={{ color: '#dc2626' }}>کلید ثبت نشده</span>
                        )}
                      </span>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      )}

      {/* Edit / Add Form */}
      {isEditing && (
        <form
          onSubmit={handleSaveProfile}
          autoComplete="off"
          style={{
            background: '#ffffff',
            border: '1px solid #94a3b8',
            borderRadius: '8px',
            padding: '14px',
            display: 'flex',
            flexDirection: 'column',
            gap: '10px',
            marginTop: '6px',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <h4 style={{ margin: 0, fontSize: '14px' }}>
              {editingId ? `ویرایش اتصال: ${formName}` : 'افزودن اتصال مدل جدید'}
            </h4>
            <button type="button" className="link-btn" onClick={cancelEdit}>
              انصراف ✕
            </button>
          </div>

          <label className="field-label">
            عنوان دلخواه اتصال:
            <input
              className="input"
              value={formName}
              onChange={(e) => setFormName(e.target.value)}
              placeholder="مثال: کلود پروژه‌ای / GPT-4o سریع"
              required
            />
          </label>

          <label className="field-label">
            ارائه‌دهنده (Provider):
            <select
              className="select"
              value={formProvider}
              onChange={(e) => handleProviderSelect(e.target.value)}
            >
              <option value="local">محلی / Ollama</option>
              <option value="openai">OpenAI</option>
              <option value="anthropic">Anthropic / Claude</option>
              <option value="gemini">Google / Gemini</option>
              <option value="custom">Custom / OpenAI-compatible</option>
            </select>
          </label>

          <label className="field-label">
            نام دقیق مدل (ورودی آزاد):
            <input
              className="input ltr"
              list="suggested-models-list"
              value={formModel}
              onChange={(e) => setFormModel(e.target.value)}
              placeholder="نام مدل دلخواه را وارد کنید"
              required
              spellCheck={false}
            />
            <datalist id="suggested-models-list">
              {(PROVIDER_METADATA[formProvider]?.suggestedModels || []).map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
            <span style={{ fontSize: '11px', color: 'var(--muted, #64748b)' }}>
              پیشنهادی: {(PROVIDER_METADATA[formProvider]?.suggestedModels || []).join(' ، ')} (یا هر مدل معتبر دیگر)
            </span>
          </label>

          {/* Base URL (only for Custom and Local) */}
          {PROVIDER_METADATA[formProvider]?.hasBaseUrl ? (
            <label className="field-label">
              آدرس سرور (Base URL):
              <input
                className="input ltr"
                value={formBaseUrl}
                onChange={(e) => setFormBaseUrl(e.target.value)}
                placeholder={PROVIDER_METADATA[formProvider]?.defaultBaseUrl || 'https://...'}
                required={formProvider === 'custom'}
                spellCheck={false}
              />
              <span style={{ fontSize: '11px', color: 'var(--muted, #64748b)' }}>
                {PROVIDER_METADATA[formProvider]?.baseUrlHint}
              </span>
            </label>
          ) : (
            <p className="detail-note" style={{ margin: '2px 0', color: '#0369a1' }}>
              ℹ {PROVIDER_METADATA[formProvider]?.baseUrlHint}
            </p>
          )}

          {/* API Key */}
          <label className="field-label">
            کلید API:
            <div style={{ display: 'flex', gap: '6px' }}>
              <input
                className="input ltr"
                type={showApiKey ? 'text' : 'password'}
                value={formApiKey}
                onChange={(e) => setFormApiKey(e.target.value)}
                placeholder={
                  keyPresentInEditing
                    ? 'کلید ذخیره شده است؛ برای حفظ، خالی بگذارید'
                    : PROVIDER_METADATA[formProvider]?.requiresKey
                    ? 'کلید API ارائه‌دهنده را وارد کنید'
                    : 'کلید API (در صورت نیاز endpoint)'
                }
                autoComplete="off"
                spellCheck={false}
                style={{ flex: 1 }}
              />
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setShowApiKey(!showApiKey)}
                style={{ fontSize: '12px', padding: '0 10px' }}
                title={showApiKey ? 'پنهان کردن کلید' : 'نمایش کلید'}
              >
                {showApiKey ? '🙈 پنهان' : '👁 نمایش'}
              </button>
            </div>
            <span style={{ fontSize: '11px', color: 'var(--muted, #64748b)' }}>
              کلید با Windows DPAPI در سرور رمزگذاری می‌شود و در لاگ یا مرورگر افشا نمی‌گردد.
            </span>
          </label>

          <label style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '13px' }}>
            <input
              type="checkbox"
              checked={formEnabled}
              onChange={(e) => setFormEnabled(e.target.checked)}
            />
            این اتصال فعال و آمادهٔ استفاده باشد
          </label>

          {/* Test connection output */}
          {testState.message && (
            <div
              style={{
                fontSize: '12px',
                padding: '8px 10px',
                borderRadius: '6px',
                background: testState.status === 'ok' ? '#f0fdf4' : testState.status === 'error' ? '#fef2f2' : '#f8fafc',
                border: `1px solid ${testState.status === 'ok' ? '#86efac' : testState.status === 'error' ? '#fca5a5' : '#cbd5e1'}`,
                color: testState.status === 'ok' ? '#166534' : testState.status === 'error' ? '#991b1b' : '#334155',
              }}
            >
              {testState.message}
            </div>
          )}

          <div style={{ display: 'flex', gap: '8px', marginTop: '6px' }}>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={runTestConnection}
              disabled={testState.testing}
              style={{ flex: 1 }}
            >
              {testState.testing ? 'در حال آزمون…' : '🔍 تست اتصال (پیام مصنوعی)'}
            </button>
            <button type="submit" className="btn btn-primary" style={{ flex: 1 }}>
              ذخیرهٔ اتصال
            </button>
            <button type="button" className="btn btn-ghost" onClick={cancelEdit}>
              انصراف
            </button>
          </div>
        </form>
      )}

      {/* Cloud Transparency Consent Modal */}
      {showConsentModal && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 9999,
            direction: 'rtl',
          }}
        >
          <div
            style={{
              background: '#ffffff',
              borderRadius: '12px',
              maxWidth: '520px',
              width: '90%',
              padding: '20px',
              boxShadow: '0 20px 25px -5px rgba(0, 0, 0, 0.2)',
              display: 'flex',
              flexDirection: 'column',
              gap: '12px',
            }}
          >
            <h3 style={{ margin: 0, fontSize: '16px', color: '#b45309' }}>
              ⚠️ شفافیت و تأیید ارسال اطلاعات به ارائه‌دهندهٔ ابری
            </h3>

            <div style={{ fontSize: '13px', lineHeight: '1.6', color: '#334155' }}>
              <p style={{ margin: '0 0 8px 0' }}>
                شما در حال انتخاب ارائه‌دهندهٔ خارجی{' '}
                <strong>«{pendingSelectProfile?.name}»</strong> هستید.
              </p>
              <div
                style={{
                  background: '#fffbeb',
                  border: '1px solid #fde68a',
                  borderRadius: '6px',
                  padding: '10px',
                  marginBottom: '10px',
                }}
              >
                <strong>اطلاعاتی که ممکن است به این ارائه‌دهنده ارسال شود:</strong>
                <ul style={{ margin: '6px 0 0 16px', padding: 0 }}>
                  <li>متن پرسش یا پیام ارسالی شما در گفتگو</li>
                  <li>بخشی از schema و ساختار جداول مجاز CRM جهت تولید پرس‌وجوی SQL</li>
                  <li>خطای اعتبارسنجی SQL در صورت نیاز به یک مرحله تصحیح خودکار (Repair)</li>
                </ul>
              </div>

              <div
                style={{
                  background: '#f0fdf4',
                  border: '1px solid #bbf7d0',
                  borderRadius: '6px',
                  padding: '8px 10px',
                  fontSize: '12px',
                  color: '#166534',
                }}
              >
                🛡 <strong>تضمین امنیتی سیستم:</strong> اطلاعات اتصال پایگاه‌داده، کلیدهای دسترسی، کلمات عبور و رکوردهای خام CRM هرگز در prompt یا به سرور خارجی ارسال نمی‌شوند.
              </div>
            </div>

            <label
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '8px',
                fontSize: '13px',
                cursor: 'pointer',
                margin: '6px 0',
              }}
            >
              <input
                type="checkbox"
                checked={consentAgreed}
                onChange={(e) => setConsentAgreed(e.target.checked)}
              />
              <strong>با ارسال اطلاعات لازم و متن پرسش به این ارائه‌دهنده موافقت دارم.</strong>
            </label>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px', marginTop: '8px' }}>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => {
                  setShowConsentModal(false)
                  setPendingSelectProfile(null)
                }}
              >
                انصراف و بازگشت
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={!consentAgreed || submittingConsent}
                onClick={handleConfirmConsent}
              >
                {submittingConsent ? 'در حال ثبت…' : 'تأیید و انتخاب برای گفتگو'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export function readModelSelection(storage) {
  const saved = storage.getItem('selectedModel')
  if (!saved) return { provider: 'local', model: 'auto' }
  try {
    const value = JSON.parse(saved)
    if (typeof value.model === 'string' && ['local', 'cloud', 'auto', 'gemini', 'custom', 'openai', 'anthropic'].includes(value.provider)) return value
  } catch (_) { /* Migrate the former plain local model id. */ }
  return { provider: 'local', model: saved }
}

export function saveModelSelection(storage, provider, model) {
  storage.setItem('selectedModel', JSON.stringify({ provider, model }))
}

export function activateModelProfile(profile, callbacks) {
  // The atomic parent callback owns both values. Calling the legacy setters
  // afterward would overwrite storage with values from their old render.
  if (callbacks.onActivateConnection) {
    callbacks.onActivateConnection(profile.provider, profile.model, profile.id)
  } else {
    callbacks.onProviderModeChange?.(profile.provider)
    callbacks.onModelChange?.(profile.model)
  }
}

export async function applyChatProfile(profile, activeProfileId, selectProfile, callbacks) {
  const result = profile.id === activeProfileId ? null : await selectProfile(profile.id)
  activateModelProfile(profile, callbacks)
  return result
}

export function modelMatchesProvider(item, provider) {
  return (provider === 'auto' && item.provider !== 'gemini') || (provider === 'cloud'
    ? item.provider === 'openai'
    : item.provider === provider)
}

export function modelSelectionWarning(provider, model, models, status) {
  if (provider === 'gemini' && model === 'auto') return 'اتصال Gemini ذخیره‌شده را صریحاً به‌عنوان مدل فعال انتخاب کنید.'
  if (status !== 'ready') return status === 'error' ? 'دریافت فهرست مدل‌ها ناموفق بود؛ دوباره بررسی کنید.' : 'در حال دریافت فهرست مدل‌ها…'
  if (model === 'auto') return models.some((item) => item.available && modelMatchesProvider(item, provider)) ? '' : 'هیچ مدل فعالی برای ارائه‌دهنده انتخاب‌شده موجود نیست.'
  const found = models.find((item) => item.id === model && modelMatchesProvider(item, provider))
  if (!found || found.available === false) return 'مدل انتخاب‌شده برای این ارائه‌دهنده موجود یا فعال نیست؛ مدل دیگری انتخاب کنید.'
  if (found.capabilities?.length && !found.capabilities.some((cap) => ['chat', 'text', 'completion', 'reasoning', 'vision', 'dashboard'].includes(cap))) return 'مدل انتخاب‌شده برای گفتگو و تولید SQL سازگار نیست.'
  return ''
}

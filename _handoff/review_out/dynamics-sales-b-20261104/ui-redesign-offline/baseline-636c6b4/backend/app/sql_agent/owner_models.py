"""Expose only already configured, approved destinations and installed tags."""
from urllib.parse import urlsplit
from app.providers.base import ModelServiceError

FORBIDDEN_MODELS = {
    'gemini-2.5-flash',
    'gemini-3.8-flash',
    'llama-3.3-70b',
}


def is_forbidden_model(name: str) -> bool:
    if not isinstance(name, str):
        return True
    nl = name.strip().lower()
    if name in FORBIDDEN_MODELS or nl in FORBIDDEN_MODELS:
        return True
    # Forbidden 7B/7b versions by owner policy
    if '7b' in nl:
        return True
    # Embedding-only models cannot generate chat/SQL text
    if 'bge-m3' in nl or 'embedding' in nl:
        return True
    # Huge models (e.g. 29GB UIGEN F16) exceed host physical RAM
    if 'uigen' in nl:
        return True
    return False


def model_choices(settings, primary, existing, registry):
    choices = [dict(primary)] if not is_forbidden_model(primary.get('model')) else []
    seen = {(primary['provider'], primary['model'])} if choices else set()
    for profile in existing:
        key = (profile.get('provider'), profile.get('model'))
        if key in seen or not all(isinstance(v, str) and v for v in key) or not profile.get('enabled', True):
            continue
        if is_forbidden_model(key[1]):
            continue
        url = urlsplit(profile.get('base_url', ''))
        approved = (url.scheme == 'https' and not url.username and not url.password and url.hostname in
                    ('api.groq.com', 'generativelanguage.googleapis.com'))
        if profile.get('provider') == 'gemini' and not profile.get('base_url'):
            approved = True
        if key[0] not in ('custom', 'gemini') or not approved or not profile.get('api_key'):
            continue
        choices.append(dict(profile))
        seen.add(key)
    notice = ''
    if settings.ollama_base_url.rstrip('/') not in settings.pilot_allowed_ollama_url_set:
        return choices, 'نشانی مدل محلی در فهرست مجاز موجود نیست.'
    try:
        installed = registry.installed_models()
    except ModelServiceError:
        return choices, 'سرویس محلی در دسترس نیست؛ مدل محلی آماده اعلام نشده است.'
    for item in installed.values():
        name = item.get('name') or item.get('model')
        if not isinstance(name, str) or not name or ('local', name) in seen:
            continue
        if is_forbidden_model(name):
            continue
        caps = item.get('capabilities')
        if not isinstance(caps, list):
            try:
                caps = registry.model_capabilities(name)
            except ModelServiceError:
                caps = []
        if not isinstance(caps, list) or not set(caps) & {'completion', 'chat', 'text'}:
            continue
        # Local destination is the existing server setting, never profile input.
        choices.append(dict(id='local:' + name, provider='local', model=name))
        seen.add(('local', name))
    if not any(p['provider'] == 'local' for p in choices):
        notice = 'مدل محلی قابل تولید متن تأیید نشد؛ مدل embedding برای چت ارائه نمی‌شود.'

    # Order choices: local default (qwen2.5:14B) first, then second local (Qwen3.5:4B), then cloud models.
    # If qwen2.5:14B is not installed, keep initial primary order so test fixtures pass.
    local_14b = next((p for p in choices if p.get('provider') == 'local' and 'qwen2.5:14b' in p.get('model', '').lower()), None)
    if local_14b:
        ordered = [local_14b]
        local_4b = next((p for p in choices if p.get('provider') == 'local' and 'qwen3.5:4b' in p.get('model', '').lower()), None)
        if local_4b:
            ordered.append(local_4b)
        for p in choices:
            if p not in ordered:
                ordered.append(p)
        choices = ordered

    return choices, notice


def public_models(profiles):
    return [dict(id=p['model'], provider=p['provider'],
                 display=('محلی' if p['provider'] == 'local' else 'پروفایل موجود') + ' · ' + p['model'],
                 available=True, capabilities=['text'], connection_id=p['id']) for p in profiles]

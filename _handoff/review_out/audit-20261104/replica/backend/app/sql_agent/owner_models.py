"""Expose only already configured, approved destinations and installed tags."""
from urllib.parse import urlsplit
from app.providers.base import ModelServiceError


def model_choices(settings,primary,existing,registry):
    choices=[dict(primary)];seen={(primary['provider'],primary['model'])}
    for profile in existing:
        key=(profile.get('provider'),profile.get('model'))
        if key in seen or not all(isinstance(v,str) and v for v in key) or not profile.get('enabled',True):continue
        url=urlsplit(profile.get('base_url',''))
        approved=(url.scheme=='https' and not url.username and not url.password and url.hostname in
                  ('api.groq.com','generativelanguage.googleapis.com'))
        if profile.get('provider')=='gemini' and not profile.get('base_url'):approved=True
        if key[0] not in ('custom','gemini') or not approved or not profile.get('api_key'):continue
        choices.append(dict(profile));seen.add(key)
    notice=''
    if settings.ollama_base_url.rstrip('/') not in settings.pilot_allowed_ollama_url_set:
        return choices,'نشانی مدل محلی در فهرست مجاز موجود نیست.'
    try:installed=registry.installed_models()
    except ModelServiceError:
        return choices,'سرویس محلی در دسترس نیست؛ مدل محلی آماده اعلام نشده است.'
    for item in installed.values():
        name=item.get('name') or item.get('model')
        if not isinstance(name,str) or not name or ('local',name) in seen:continue
        caps=item.get('capabilities')
        if not isinstance(caps,list):
            try:caps=registry.model_capabilities(name)
            except ModelServiceError:caps=[]
        if not isinstance(caps,list) or not set(caps)&{'completion','chat','text'}:continue
        # Local destination is the existing server setting, never profile input.
        choices.append(dict(id='local:'+name,provider='local',model=name))
        seen.add(('local',name))
    if not any(p['provider']=='local' for p in choices):notice='مدل محلی قابل تولید متن تأیید نشد؛ مدل embedding برای چت ارائه نمی‌شود.'
    return choices,notice


def public_models(profiles):
    return [dict(id=p['model'],provider=p['provider'],display=('محلی' if p['provider']=='local' else 'پروفایل موجود')+' · '+p['model'],
        available=True,capabilities=['text'],connection_id=p['id']) for p in profiles]

"""Local-owner egress: fixed public questions and a process-local call ceiling.

SQL/result-based repair prompts are outside P3's question/schema-only payload.
The normal agent's repair budget/validation are unchanged for other entrypoints.
"""
from threading import Lock
import json
import os
from app.providers.base import ModelServiceError
from app.sql_agent.owner_scope import PUBLIC_SQL_QUESTIONS


class OwnerProviderFactory:
    def __init__(self, settings, profile, *, factory=None, max_calls=5, catalog_snapshot=None, profiles=(), conversational=False, authorization_check=None, catalog_llm=False, chain=None, chain_config=None, selected_model_only=False):
        if factory is None:
            from app.providers.factory import ProviderFactory
            factory=ProviderFactory(settings)
        self.factory=factory
        self.settings=settings
        self.profile=dict(profile)
        seen = set()
        deduped = []
        for p in (profile, *profiles):
            k = (p.get('provider'), p.get('model'), p.get('id'), p.get('connection_id'))
            if k not in seen:
                seen.add(k)
                deduped.append(dict(p))
        self.profiles=tuple(deduped)
        self.max_calls=max_calls
        self.catalog_snapshot=catalog_snapshot
        self.conversational=conversational
        self.authorization_check=authorization_check
        self.catalog_llm=catalog_llm is True
        self._lock=Lock()
        self._counts={'calls':0,'blocked':0}
        self.selected_model_only = selected_model_only
        if selected_model_only:
            self.chain = None
        elif chain is not None:
            self.chain = chain
        else:
            self._init_chain(chain_config)

    def _init_chain(self, chain_config=None):
        from app.sql_agent.multi_provider_chain import MultiProviderChain, ProviderChainConfig
        chain_profiles = {}
        prim_prov = self.profile.get('provider', '')
        prim_model = self.profile.get('model', '')

        if prim_prov == 'local' or 'qwen' in prim_model.lower():
            prim_target = 'local'
        elif prim_prov == 'gemini':
            if 'flash-lite' in prim_model.lower() or 'flash_lite' in prim_model.lower():
                prim_target = 'gemini-3.5-flash-lite'
            elif 'flash' in prim_model.lower():
                prim_target = 'gemini-3.5-flash'
            else:
                prim_target = 'gemini-3.5-flash-lite'
        elif prim_prov in ('custom', 'groq') or 'groq' in prim_model.lower() or 'gpt-oss' in prim_model.lower():
            prim_target = 'groq'
        else:
            prim_target = prim_model or 'primary'

        standard_base = ['gemini-3.5-flash-lite', 'gemini-3.5-flash', 'groq', 'local']
        if prim_target in standard_base:
            default_order = [prim_target] + [t for t in standard_base if t != prim_target]
        else:
            default_order = [prim_target] + standard_base

        for p in self.profiles:
            if p.get('provider') == 'custom' or 'groq' in p.get('name', '').lower() or p.get('model') == 'openai/gpt-oss-120b':
                chain_profiles['groq'] = dict(p)
                chain_profiles['openai/gpt-oss-120b'] = dict(p)
            elif p.get('provider') == 'gemini':
                chain_profiles['gemini-3.5-flash-lite'] = dict(p, model='gemini-3.5-flash-lite')
                chain_profiles['gemini-3.5-flash'] = dict(p, model='gemini-3.5-flash')
            elif p.get('provider') == 'local':
                chain_profiles['local'] = dict(p)

        if prim_target == 'local':
            chain_profiles['local'] = dict(self.profile)
        elif prim_target in ('groq', 'openai/gpt-oss-120b'):
            chain_profiles['groq'] = dict(self.profile)
            chain_profiles['openai/gpt-oss-120b'] = dict(self.profile)
        elif prim_prov == 'gemini':
            chain_profiles[prim_target] = dict(self.profile)

        import os
        if 'groq' not in chain_profiles and not os.environ.get('PHASE3_MATRIX_JSON') and not os.environ.get('SQL_HOST', '').startswith('offline'):
            try:
                from app.sql_agent.owner_runtime import load_config
                cfg = load_config()
                if 'groq_profile' in cfg:
                    chain_profiles['groq'] = cfg['groq_profile']
                    chain_profiles['openai/gpt-oss-120b'] = cfg['groq_profile']
            except Exception:
                pass

        if 'local' not in chain_profiles:
            chain_profiles['local'] = {'provider': 'local', 'model': getattr(self.settings, 'ollama_model', 'qwen2.5:14B')}

        cfg = chain_config or ProviderChainConfig(order=default_order)
        self.chain = MultiProviderChain(self.factory, chain_profiles, config=cfg, owner_policy=self)

    def set_local_only(self, local_only: bool = True):
        if hasattr(self, 'chain') and self.chain is not None:
            self.chain.config.local_only = bool(local_only)

    def set_chain_order(self, order: list):
        if hasattr(self, 'chain') and self.chain is not None:
            self.chain.config.order = list(order)

    @property
    def calls(self):return self._counts['calls']
    @calls.setter
    def calls(self,value):self._counts['calls']=value
    @property
    def blocked(self):return self._counts['blocked']
    @blocked.setter
    def blocked(self,value):self._counts['blocked']=value

    def for_profile(self,profile):
        """Request-local selection; approved destinations and counters stay shared."""
        from app.sql_agent.owner_models import is_forbidden_model
        mod = profile.get('model') if isinstance(profile, dict) else None
        if is_forbidden_model(mod):
            raise ModelServiceError('PROHIBITED_MODEL', 'مدل انتخابی ممنوع است.', 403)
        matched = None
        if isinstance(profile, dict):
            for p in self.profiles:
                if dict(profile) == p:
                    matched = p; break
                if profile.get('id') and (p.get('id') == profile.get('id') or p.get('connection_id') == profile.get('id')):
                    matched = p; break
                if profile.get('connection_id') and (p.get('id') == profile.get('connection_id') or p.get('connection_id') == profile.get('connection_id')):
                    matched = p; break
                if p.get('provider') == profile.get('provider') and p.get('model') == profile.get('model'):
                    matched = p; break
        if matched is None:
            raise ModelServiceError('PROFILE_CHANGED', f'پروفایل انتخاب‌شده مجاز نیست: {mod}', 403)
        profile = matched
        if dict(profile)==self.profile:return self
        child=OwnerProviderFactory(self.settings,profile,factory=self.factory,max_calls=self.max_calls,
            catalog_snapshot=self.catalog_snapshot,profiles=self.profiles,conversational=self.conversational,
            authorization_check=self.authorization_check,catalog_llm=self.catalog_llm,
            selected_model_only=self.selected_model_only)
        child._counts=self._counts;child._lock=self._lock
        return child

    def _approved_language_destination(self):
        from urllib.parse import urlsplit
        if self.profile.get('env_extra'):
            from app.providers.extra_openai import extra_profiles
            return self.selected_model_only and self.profile in extra_profiles()
        if self.catalog_llm and self.profile.get('provider')=='local':
            # Local profiles carry only an installed model; URL is server-owned.
            return self.settings.ollama_base_url.rstrip('/') in self.settings.pilot_allowed_ollama_url_set
        url=urlsplit(self.profile.get('base_url',''))
        is_groq = (url.hostname=='api.groq.com')
        is_gemini = (self.profile.get('provider')=='gemini' and (url.hostname in ('generativelanguage.googleapis.com','') or not self.profile.get('base_url')))
        return bool(url.scheme in ('https', '') and not url.username and not url.password and (is_groq or is_gemini))

    def metrics(self):
        with self._lock:return {'provider_calls':self.calls,'payload_policy_checks':self.calls,'blocked_payloads':self.blocked,'provider_call_limit':self.max_calls}

    def create_from_profile(self, profile, *, request_snapshot=None, owner_schema=None):
        if self.authorization_check is not None:self.authorization_check()
        if not any(dict(profile)==p for p in self.profiles):
            raise ModelServiceError('PROFILE_CHANGED','پروفایل تأییدشده تغییر کرده است؛ اجرا متوقف شد.')
        if owner_schema is not None and (owner_schema not in ("understand", "understood_sql", "record_guidance", "fluent_answer", "schema_semantics") or not self.catalog_llm
                                         or not self._approved_language_destination() or dict(profile) != self.profile):
            raise ModelServiceError('CATALOG_PAYLOAD_BLOCKED','پروفایل فهم درخواست تأیید نشده است.',403)
        provider_profile = profile
        if (self.selected_model_only and profile.get("provider") == "gemini"
                and os.environ.get("GEMINI_KEY_FROM_ENV") == "true" and self.settings.gemini_api_key):
            provider_profile = {**profile, "api_key": self.settings.gemini_api_key}
        delegate = self.factory.create_from_profile(provider_profile)
        policy=self
        snapshot=request_snapshot if request_snapshot is not None else self.catalog_snapshot
        class Guarded:
            name=getattr(delegate,'name','custom')
            model=getattr(delegate,'model',profile['model'])
            def generate(self,prompt,**kwargs):
                allowed={'system','max_tokens','json_mode','timeout_seconds'}
                if policy.catalog_llm:
                    from app.sql_agent.record_analysis import clean_text
                    if (set(kwargs)-allowed or kwargs.get('json_mode') is not True or not isinstance(kwargs.get('system'),str)):
                        raise ModelServiceError('CATALOG_PAYLOAD_BLOCKED','قرارداد تولید SQL معتبر نیست.',403)
                    if policy.authorization_check is not None:policy.authorization_check()
                    with policy._lock:
                        if policy.max_calls is not None and policy.calls>=policy.max_calls:raise ModelServiceError('LOCAL_PROVIDER_LIMIT','سقف فراخوانی مدل پایان یافته است.')
                        policy.calls+=1
                    options = dict(kwargs, system=clean_text(kwargs['system']))
                    if owner_schema == "schema_semantics":
                        document = json.loads(prompt)
                        if (not policy.selected_model_only or not policy.settings.schema_builder_enabled
                                or not isinstance(document, dict) or set(document) != {"metadata"}
                                or not isinstance(document["metadata"], dict)):
                            raise ModelServiceError("CATALOG_PAYLOAD_BLOCKED", "درخواست معنای اسکیما معتبر نیست.", 403)
                        return delegate.generate(prompt, **options)
                    if owner_schema == "fluent_answer":
                        document = json.loads(prompt)
                        if (not policy.selected_model_only or not policy.settings.fluent_answer_enabled
                                or set(document) != {"question", "sql", "results"}
                                or not isinstance(document["question"], str)
                                or not isinstance(document["sql"], list)
                                or not isinstance(document["results"], list)
                                or sum(len(result["rows"]) for result in document["results"]) > 20):
                            raise ModelServiceError("CATALOG_PAYLOAD_BLOCKED", "درخواست توضیح SQL معتبر نیست.", 403)
                        return delegate.generate(prompt, **options)
                    if owner_schema is not None:
                        options["temperature"] = 0
                        if profile["provider"] == "gemini":
                            from app.text2sql.understanding import RECORD_GUIDANCE_SCHEMA, SCHEMA, SQL_SCHEMA

                            schema = {"understand": SCHEMA, "understood_sql": SQL_SCHEMA,
                                      "record_guidance": RECORD_GUIDANCE_SCHEMA}[owner_schema]
                            options["json_schema"] = {"name": owner_schema, "strict": True, "schema": schema}
                    if owner_schema == "record_guidance":
                        document = json.loads(prompt)
                        record = document.pop("record", None)
                        if not isinstance(record, dict) or not record.keys() <= {"title", "description", "state", "owner"}:
                            raise ModelServiceError("CATALOG_PAYLOAD_BLOCKED", "رکورد راهنمایی معتبر نیست.", 403)
                        document = json.loads(clean_text(json.dumps(document, ensure_ascii=False)))
                        return delegate.generate(json.dumps({**document, "record": record}, ensure_ascii=False), **options)
                    return delegate.generate(clean_text(prompt), **options)
                from app.sql_agent.owner_scope import catalog_request
                contract=catalog_request(prompt,snapshot) if snapshot is not None else None
                admitted=(contract is not None if snapshot is not None else prompt in PUBLIC_SQL_QUESTIONS)
                if (not admitted or set(kwargs)-allowed
                        or kwargs.get('json_mode') is not True or not isinstance(kwargs.get('system'),str)):
                    with policy._lock:policy.blocked+=1
                    raise ModelServiceError('LOCAL_PAYLOAD_BLOCKED','این payload یا repair در مجوز سؤال عمومی و schema نیست؛ به مدل ارسال نشد.')
                with policy._lock:
                    if policy.max_calls is not None and policy.calls>=policy.max_calls:
                        raise ModelServiceError('LOCAL_PROVIDER_LIMIT','سقف فراخوانی مدل این اجرای محلی تمام شد.')
                    policy.calls+=1
                # Original question, names, history and CRM rows never cross
                # this boundary. Only catalog identifiers and observed enums.
                if contract is not None:
                    prompt='CATALOG_REQUEST='+json.dumps(contract,ensure_ascii=False)
                return delegate.generate(prompt,**kwargs)
        return Guarded()

    def select_profile(self,provider,model):
        from app.sql_agent.owner_models import is_forbidden_model
        if is_forbidden_model(model):
            raise ModelServiceError('PROHIBITED_MODEL', 'مدل انتخابی ممنوع است.', 403)
        matches=[p for p in self.profiles if (provider is None or p['provider']==provider) and (p['model']==model or p.get('id')==model or p.get('connection_id')==model)]
        if not matches:
            raise ModelServiceError('PROFILE_UNAVAILABLE', f'مدل انتخاب‌شده ({model or provider}) در پروفایل‌های مجاز این اجرا موجود نیست؛ مدل دیگری جایگزین نشد.', 404)
        if any(p!=matches[0] for p in matches):
            raise ModelServiceError('PROFILE_AMBIGUOUS','چند پروفایل متفاوت برای این انتخاب موجود است؛ اجرا متوقف شد.')
        return dict(matches[0])

    def create_interpreter(self,request,*,request_snapshot):
        if self.authorization_check is not None:self.authorization_check()
        from urllib.parse import urlsplit
        from app.sql_agent.language_interpreter import SafeLanguageRequest,SYSTEM
        if not isinstance(request,SafeLanguageRequest):raise ModelServiceError('INTERPRETATION_PAYLOAD_BLOCKED','قرارداد تفسیر تأیید نشده است.',403)
        doc=request.document();snapshot=request_snapshot
        allowed=(set(snapshot.chat_entities or snapshot.sources)|({'account'}&set(snapshot.sources)))-{'stringmap'}
        compatible=(set(doc['schema'])<=allowed and all(set(cols)<=set(snapshot.sources[k]['columns']) for k,cols in doc['schema'].items()))
        if (not self._approved_language_destination() or not compatible
                or doc['semantic_version']!=(snapshot.semantic_version or snapshot.catalog_version)):
            raise ModelServiceError('INTERPRETATION_PAYLOAD_BLOCKED','سقف منابع تفسیر تأیید نشده است.',403)
        delegate=self.factory.create_from_profile(dict(self.profile));policy=self
        class Interpreter:
            name=getattr(delegate,'name',policy.profile['provider'])
            model=policy.profile['model']
            def generate(self,prompt,**kwargs):
                if (prompt!='LANGUAGE_REQUEST='+request.wire or kwargs.get('system')!=SYSTEM or kwargs.get('json_mode') is not True
                        or set(kwargs)-{'system','json_mode','max_tokens','timeout_seconds'}):
                    raise ModelServiceError('INTERPRETATION_PAYLOAD_BLOCKED','متن آزاد در payload تفسیر پذیرفته نمی‌شود.',403)
                with policy._lock:
                    if policy.max_calls is not None and policy.calls>=policy.max_calls:raise ModelServiceError('LOCAL_PROVIDER_LIMIT','سقف فراخوانی این اجرا پایان یافته است.')
                    policy.calls+=1
                return delegate.generate(prompt,**kwargs)
        return Interpreter()

    def create_conversation_agent(self,request,*,request_snapshot):
        if self.authorization_check is not None:self.authorization_check()
        from app.sql_agent.conversational_agent import SafeTurnRequest,SYSTEM,response_schema
        from app.sql_agent.language_interpreter import SafeLanguageRequest
        if not isinstance(request,SafeTurnRequest):raise ModelServiceError('AGENT_PAYLOAD_BLOCKED','قرارداد Agent تأیید نشده است.',403)
        doc=request.document()
        # Reuse the same schema/version/approved-destination ceiling.
        safe=SafeLanguageRequest(json.dumps(doc['request']))
        self.create_interpreter(safe,request_snapshot=request_snapshot)
        requested=doc['state'].get('requested_status')
        if requested:
            column,values=requested.split(':',1);entity=doc['state'].get('status_entity')
            options=request_snapshot.sources.get(entity,{}).get('option_values',{}).get(column,{})
            if options.get('status')!='observed_metadata_unambiguous' or not {int(v) for v in values.split(',')}<={v['value'] for v in options.get('values',())}:
                raise ModelServiceError('AGENT_PAYLOAD_BLOCKED','قید وضعیت از metadata همین موجودیت تأیید نشده است.',403)
        scope=doc['state'].get('scope') or {}
        for predicate in scope.get('filters',[]):
            options=request_snapshot.sources.get(scope.get('entity'),{}).get('option_values',{}).get(predicate['column'],{})
            if (options.get('status')!='observed_metadata_unambiguous' or
                    not set(predicate['values'])<={v['value'] for v in options.get('values',())}):
                raise ModelServiceError('AGENT_PAYLOAD_BLOCKED','فیلتر خلاصه گفتگو از metadata مجاز نیست.',403)
        delegate=self.factory.create_from_profile(dict(self.profile));policy=self
        class Conversation:
            name=getattr(delegate,'name',policy.profile['provider'])
            model=policy.profile['model']
            fallback_model=policy.profile.get('fallback_model')
            def with_model(self, new_model):
                new_profile = dict(policy.profile, model=new_model)
                if any(p['model']==new_model for p in policy.profiles):
                    return policy.for_profile(new_profile).create_conversation_agent(request, request_snapshot=request_snapshot)
                if hasattr(delegate, '_with_model'):
                    c = Conversation()
                    c.delegate = delegate._with_model(new_model)
                    c.model = new_model
                    c.name = getattr(c.delegate, 'name', new_profile['provider'])
                    return c
                return self
            def generate(self,prompt,**kwargs):
                active_delegate = getattr(self, 'delegate', delegate)
                if (prompt!='CONVERSATION_REQUEST='+request.wire or kwargs.get('system')!=SYSTEM or kwargs.get('json_mode') is not True
                        or kwargs.get('json_schema')!=response_schema(request)
                        or set(kwargs)-{'system','json_mode','json_schema','max_tokens','timeout_seconds'}):
                    raise ModelServiceError('AGENT_PAYLOAD_BLOCKED','متن آزاد به Agent داده ارسال نشد.',403)
                with policy._lock:
                    if policy.max_calls is not None and policy.calls>=policy.max_calls:raise ModelServiceError('LOCAL_PROVIDER_LIMIT','سقف مدل پایان یافته است.')
                    policy.calls+=1
                if policy.catalog_llm:
                    from app.sql_agent.record_analysis import clean_text
                    outbound=request.document();outbound['current_question']=clean_text(request.current_question)
                    outbound['response_contract']=response_schema(request)['schema']
                    prompt='CONVERSATION_REQUEST='+json.dumps(outbound,ensure_ascii=False)
                return active_delegate.generate(prompt,**kwargs)
        return Conversation()

    def create_general(self,current_message,*,public_window=None):
        if self.authorization_check is not None:self.authorization_check()
        """The approved Groq-only public-conversation scope is independent
        of, and cannot relax, the SQL generation guard above.
        """
        from urllib.parse import urlsplit
        from app.services.current_message_intent import current_message_route,GENERAL_SYSTEM_PROMPT
        from app.services.conversation_flow import PublicWindow,public_followup,MAX_PUBLIC_CHARS,MAX_PUBLIC_PAIRS
        if public_window is None:public_window=PublicWindow()
        if (not isinstance(public_window,PublicWindow) or len(public_window.messages)>MAX_PUBLIC_PAIRS*2
                or len(public_window.messages)%2 or len(public_window.references)!=len(public_window.messages)//2
                or any(not isinstance(pair,tuple) or len(pair)!=2 or not isinstance(pair[1],str)
                    or pair[0]!=('user' if i%2==0 else 'assistant') for i,pair in enumerate(public_window.messages))
                or sum(len(text) for _,text in public_window.messages)>MAX_PUBLIC_CHARS):
            raise ModelServiceError('GENERAL_PAYLOAD_BLOCKED','منشأ بخش عمومی گفتگو تأیید نشده است.',403)
        if (not self._approved_language_destination()
                or not (current_message_route(current_message)=='GENERAL_CHAT'
                    or public_window.messages and public_followup(current_message))):
            raise ModelServiceError('GENERAL_PAYLOAD_BLOCKED','پیام عمومی یا پروفایل Groq این درخواست تأیید نشد.',403)
        delegate=self.factory.create_from_profile(dict(self.profile));policy=self
        class CurrentMessage:
            name=getattr(delegate,'name',policy.profile['provider'])
            model=policy.profile['model']
            fallback_model=policy.profile.get('fallback_model')
            def _reserve(self):
                with policy._lock:
                    if policy.max_calls is not None and policy.calls>=policy.max_calls:
                        raise ModelServiceError('LOCAL_PROVIDER_LIMIT','سقف فراخوانی این اجرا پایان یافته است.')
                    policy.calls+=1

            def _call_delegate(self, active_del, prompt, **kwargs):
                if public_window.messages:
                    messages=[dict(role=role,content=text) for role,text in public_window.messages]
                    return active_del.chat([*messages,dict(role='user',content=prompt)],**kwargs)
                return active_del.generate(prompt,**kwargs)
            def stream(self,prompt,**kwargs):
                if (prompt!=current_message or kwargs.get('system')!=GENERAL_SYSTEM_PROMPT
                        or set(kwargs)-{'system','max_tokens','timeout_seconds','cancel_event'}):
                    with policy._lock:policy.blocked+=1
                    raise ModelServiceError('GENERAL_PAYLOAD_BLOCKED','قرارداد پاسخ عمومی جریانی تأیید نشده است.',403)
                if hasattr(policy, 'chain') and policy.chain is not None:
                    reply, prov_name, mod_name = policy.chain.execute(
                        'general_chat', prompt, system=kwargs.get('system') or GENERAL_SYSTEM_PROMPT,
                        max_tokens=kwargs.get('max_tokens', 1200)
                    )
                    from app.providers.base import StreamChunk
                    if reply.content:
                        yield StreamChunk(content=reply.content, done=False, provider=prov_name, model=mod_name)
                    yield StreamChunk(content='', done=True, usage=reply.usage, provider=prov_name, model=mod_name, finish_reason=reply.finish_reason)
                    return
                messages=[dict(role=role,content=text) for role,text in public_window.messages]
                attempts = 3 if policy.selected_model_only else 1
                for attempt in range(attempts):
                    self._reserve()
                    emitted = False
                    try:
                        for chunk in delegate.stream_chat([*messages,dict(role='user',content=prompt)],**kwargs):
                            emitted = True
                            yield chunk
                        return
                    except ModelServiceError as exc:
                        if emitted or exc.status_code != 503 or attempt + 1 == attempts:
                            raise
                        cancel_event = kwargs.get('cancel_event')
                        if cancel_event is not None and cancel_event.wait(0.5):
                            raise ModelServiceError('REQUEST_CANCELLED','درخواست متوقف شد.',409) from None
                        if cancel_event is None:
                            from time import sleep
                            sleep(0.5)
            def generate(self,prompt,**kwargs):
                if (prompt!=current_message or kwargs.get('system')!=GENERAL_SYSTEM_PROMPT
                        or set(kwargs)-{'system','max_tokens','timeout_seconds'}):
                    with policy._lock:policy.blocked+=1
                    raise ModelServiceError('GENERAL_PAYLOAD_BLOCKED','فقط پیام عمومی جاری و دستور ثابت قابل ارسال است.',403)
                if hasattr(policy, 'chain') and policy.chain is not None:
                    reply, prov_name, mod_name = policy.chain.execute(
                        'general_chat', prompt, system=kwargs.get('system') or GENERAL_SYSTEM_PROMPT,
                        max_tokens=kwargs.get('max_tokens', 1200)
                    )
                    return reply
                if policy.selected_model_only:
                    from time import sleep
                    for attempt in range(3):
                        self._reserve()
                        try:
                            return self._call_delegate(delegate, prompt, **kwargs)
                        except ModelServiceError as exc:
                            if exc.status_code != 503 or attempt == 2:
                                raise
                            sleep(0.5)
                self._reserve()
                active_del = delegate
                try:
                    return self._call_delegate(active_del, prompt, **kwargs)
                except ModelServiceError as exc:
                    if exc.code == 'GEMINI_QUOTA' or getattr(exc, 'status_code', None) == 429:
                        raise
                    transient = (exc.code in ('GEMINI_TIMEOUT','GEMINI_UNAVAILABLE','MODEL_TIMEOUT')
                                 or (exc.code in ('OPENAI_REQUEST_FAILED','GEMINI_SERVICE_ERROR') and exc.status_code in (502,503,504)))
                    if not transient: raise
                    import time
                    time.sleep(0.5)
                    fallback = policy.profile.get('fallback_model') or ('gemini-3.5-flash' if getattr(policy.profile,'model','')=='gemini-3.5-flash-lite' else None)
                    if fallback and hasattr(active_del, '_with_model'):
                        try: active_del = active_del._with_model(fallback)
                        except Exception: pass
                    return self._call_delegate(active_del, prompt, **kwargs)
        return CurrentMessage()

"""Local admin APIs share the existing authenticated owner session and CSRF gate."""
from fastapi import APIRouter,Depends,HTTPException,Request
from starlette.concurrency import run_in_threadpool
from threading import Lock
from app.core.auth import get_authorized_principal
from app.sql_agent.catalog import CatalogConfigError

def is_admin(principal,container):
    return (getattr(principal,'auth_source','')=='local_owner_session' and
        getattr(principal,'catalog_admin',False) is True and
        getattr(container,'catalog_admin_pair',None)==principal.pair_key())

def install(app,container):
    mutation_lock=Lock()
    def admin(principal=Depends(get_authorized_principal)):
        if not is_admin(principal,container):raise HTTPException(403,'دسترسی ادمین کاتالوگ تأیید نشده است.')
        return principal
    local=APIRouter(prefix='/api/catalog')
    def store():
        result=getattr(container,'semantic_catalog_store',None)
        if result is None:raise HTTPException(503,'موتور کاتالوگ فعال نیست.')
        return result
    def guarded(fn):
        try:return fn()
        except CatalogConfigError as exc:raise HTTPException(409,str(exc)) from None
        except Exception:raise HTTPException(503,'عملیات کاتالوگ انجام نشد؛ نسخه قبلی حفظ شد.') from None
    def mutate(fn):
        if not mutation_lock.acquire(blocking=False):raise HTTPException(409,'یک عملیات کاتالوگ در حال اجراست؛ پس از پایان آن دوباره اقدام کنید.')
        try:return guarded(fn)
        finally:mutation_lock.release()
    async def body(request):
        import json
        raw=await request.body()
        if len(raw)>65536:raise HTTPException(413,'درخواست بیش از سقف است.')
        try:value=json.loads(raw)
        except ValueError:raise HTTPException(400,'درخواست JSON معتبر نیست.') from None
        if not isinstance(value,dict):raise HTTPException(400,'ساختار درخواست معتبر نیست.')
        return value
    @local.get('/entities')
    def entities(offset:int=0,limit:int=5,current=Depends(admin)):
        def discover():
            result = store().discover(offset,limit)
            engine = getattr(getattr(container, 'chat_service', None), '_unified_sql', None)
            manager = getattr(engine, 'schema_manager', None)
            active = manager.state() if manager is not None else None
            for item in result['items']:
                detail = (active or {}).get('source_details', {}).get(f"[dbo].[{item['source']}]")
                item['label'] = detail['title'] if detail else (item['source'] if item['label'] == item['id'] else item['label'])
                item['schema_status_label'] = f"فعال در v{active['active']}" if detail else 'قابل افزودن'
            return result
        return guarded(discover)
    @local.get('/state')
    def state(current=Depends(admin)):return guarded(lambda:store().current())
    @local.get('/coverage')
    def coverage(current=Depends(admin)):
        from app.sql_agent.catalog import catalog_coverage
        return guarded(lambda:catalog_coverage(store().apply(store().base)))
    def application_reader(current):
        reader=getattr(container,'catalog_application_reader',None)
        if reader is None:raise CatalogConfigError('اتصال رسمی metadata با هویت و مهلت مجاز تنظیم نشده است؛ اتصال SQL جای آن نیست.')
        if getattr(getattr(reader,'scope',None),'tenant',None)!=current.organization_id:
            raise CatalogConfigError('دامنه مشتری اتصال metadata با نشست جاری یکسان نیست.')
        return reader
    @local.get('/metadata/entities')
    async def metadata_entities(current=Depends(admin)):
        return await run_in_threadpool(guarded,lambda:application_reader(current).discover())
    @local.post('/metadata/extract')
    async def metadata_extract(request:Request,current=Depends(admin)):
        data=await body(request)
        if set(data)!={'entities','generation'}:raise HTTPException(400,'موجودیت‌های منتخب و نسخه لازم‌اند.')
        return await run_in_threadpool(mutate,lambda:store().extract_application_metadata(
            data['entities'],application_reader(current),current.user_id,data['generation']))
    @local.post('/metadata/semantics')
    async def metadata_semantics(request:Request,current=Depends(admin)):
        data=await body(request)
        if set(data)!={'draft_id','revision','definitions'}:raise HTTPException(400,'پیش‌نویس، نسخه و تعریف مستند لازم است.')
        return await run_in_threadpool(mutate,lambda:store().review_application_semantics(
            data['draft_id'],data['definitions'],current.user_id,data['revision']))
    @local.post('/check-data')
    async def check_data(request:Request,current=Depends(admin)):
        data=await body(request)
        if set(data)-{'offset','limit'}:raise HTTPException(400,'فقط صفحه منابع پذیرفته می‌شود.')
        return await run_in_threadpool(mutate,lambda:store().discover(data.get('offset',0),data.get('limit',5),check_data=True))
    @local.post('/extract')
    async def extract(request:Request,current=Depends(admin)):
        data=await body(request)
        if set(data)!={'entities','generation'}:raise HTTPException(400,'شناسه‌های منابع و نسخه پنل لازم‌اند.')
        return await run_in_threadpool(mutate,lambda:store().extract(data['entities'],current.user_id,data['generation']))
    @local.post('/review')
    async def review(request:Request,current=Depends(admin)):
        data=await body(request)
        if set(data)!={'draft_id','revision','changes'}:raise HTTPException(400,'ساختار بازبینی معتبر نیست.')
        return await run_in_threadpool(mutate,lambda:store().review(data['draft_id'],data['changes'],current.user_id,data['revision']))
    @local.post('/publish')
    async def publish(request:Request,current=Depends(admin)):
        data=await body(request)
        if set(data)-{'generation','draft_id','enabled','rollback'} or 'generation' not in data:raise HTTPException(400,'ساختار انتشار معتبر نیست.')
        actions=[k for k in ('draft_id','enabled','rollback') if k in data]
        if len(actions)!=1:raise HTTPException(400,'فقط یک عملیات انتشار پذیرفته می‌شود.')
        return await run_in_threadpool(mutate,lambda:store().publish(current.user_id,data['generation'],**{k:data[k] for k in actions}))
    app.include_router(local)

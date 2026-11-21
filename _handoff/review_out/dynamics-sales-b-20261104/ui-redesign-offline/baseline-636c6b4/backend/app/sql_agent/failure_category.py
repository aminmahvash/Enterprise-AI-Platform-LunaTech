"""Stable public failure classes; never classify by leaking native error text."""
def exception_category(exc,stage):
    inherited=getattr(exc,'error_category',None)
    if inherited in ('provider_error','invalid_plan','permission_denied','sql_error'):return inherited
    from app.sql_agent.catalog import SqlAccessDenied
    code=getattr(exc,'code','')
    reason=getattr(exc,'reason','')
    if code in ('MODEL_JSON_INVALID','MODEL_OUTPUT_EMPTY','MODEL_OUTPUT_INCOMPLETE'):return 'invalid_plan'
    if isinstance(exc,(PermissionError,SqlAccessDenied)) or reason=='permission' or code in ('OWNER_ACCESS_REVOKED','PROFILE_CHANGED'):
        return 'permission_denied'
    if stage=='sql':
        from app.sql_agent.trace import _odbc_codes
        state,native=_odbc_codes(exc)
        return 'permission_denied' if state=='42501' or state=='42000' and native in (229,230) else 'sql_error'
    if stage=='provider':return 'provider_error'
    if code.startswith(('AGENT_','INTERPRETATION_')):return 'invalid_plan'
    if code.startswith(('OPENAI_','GEMINI_','MODEL_','PROVIDER_','REQUEST_DEADLINE')):return 'provider_error'
    return 'invalid_plan' if stage=='interpretation' else 'sql_error'

def result_category(meta):
    if meta.get('error_category'):return meta['error_category']
    status=meta.get('status');reason=meta.get('reason','')
    if status=='clarify':return 'clarification'
    if reason in ('sql_authorization_expired','data_access_not_approved','note_access_denied'):return 'permission_denied'
    if status=='execution_failed':return 'sql_error'
    if status in ('generation_failed','provider_wait_timeout'):return 'provider_error'
    return None

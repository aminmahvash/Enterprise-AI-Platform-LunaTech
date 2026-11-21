"""Bounded owner RAG pilot using existing BGE-M3, RAGPipeline and Chroma.

Dynamics is never changed. Five explicitly scoped records are re-read before
every search; missing/changed records are removed/refreshed in the private
external index. This is not the public multi-user RAG rollout.
"""
import os
os.environ['HF_HUB_OFFLINE']='1'
os.environ['TRANSFORMERS_OFFLINE']='1'
os.environ['HF_HUB_DISABLE_TELEMETRY']='1'
import argparse,hashlib,hmac,json,logging,re
from pathlib import Path
from datetime import datetime,timezone
from dataclasses import replace
logging.disable(logging.CRITICAL)


def run(report_path):
    from app.core.config import get_settings
    from app.sql_agent import owner_runtime as runtime,owner_enrollment as enrollment
    from app.sql_agent.catalog import PersonalSqlGrant,with_approved_contracts
    from app.sql_agent.sql_budget import BudgetStore,sql_category
    from app.sql_agent.semantic_catalog import SemanticCatalogStore,execute_authorized
    from app.sql_agent.validator import validate_and_bound
    from app.sql_agent.executor import SqlExecutor,CatalogIncidentSqlService
    from app.sql_agent.record_analysis import clean_text
    from app.rag.pipeline import RAGPipeline
    from app.rag.chroma_store import ChromaVectorStore
    from app.rag.chunker import Chunker
    from app.providers.embeddings import EmbeddingProviderFactory
    cfg=runtime.load_config();enrollment.check_continuous(cfg)
    settings=get_settings().model_copy(deep=True)
    if settings.embedding_provider!='local':raise PermissionError('EXISTING_LOCAL_EMBEDDING_REQUIRED')
    settings.sql_agent_timeout=min(settings.sql_agent_timeout,15);settings.sql_agent_max_rows=min(settings.sql_agent_max_rows,20)
    budget=enrollment.registered_budget(cfg);before=budget.inspect()['automatic']
    root=runtime.config_path().parent/('rag-pilot-'+cfg['enrollment_id'][:12]);enrollment.protect_folder(root)
    manifest=BudgetStore(root/'members.bin')
    snapshot=enrollment.restricted_snapshot()
    grant=PersonalSqlGrant('LunaGroup_MSCRM',snapshot.catalog_version,
        tuple((s['schema']+'.'+s['physical_name'],tuple(s['columns'])) for s in snapshot.sources.values()),
        runtime.authorization_end(cfg),approved_contracts=enrollment.CONTRACTS)
    snapshot=with_approved_contracts(replace(snapshot,access_grant=grant,catalog_llm=True))
    snapshot=SemanticCatalogStore(runtime.config_path().parent/'semantic-catalog',snapshot).apply(snapshot)
    client=runtime.OwnerReadOnlyClient(settings,None,budget=budget)
    executor=SqlExecutor(settings,client=client)
    report=dict(start_utc=datetime.now(timezone.utc).isoformat(),sql_start=before,scope='five selected incident records and their typed latest notes',
        provider_calls=0,model='BAAI/bge-m3',embedding_provider='existing_local',offline_weights_only=True,
        dynamics_changes=0,scope_hash=cfg['scope_hash'],index_path=str(root),result='RUNNING')
    def save():
        report['checked_utc']=datetime.now(timezone.utc).isoformat();report['sql_end']=budget.inspect()['automatic']
        Path(report_path).write_text(json.dumps(report,indent=2),encoding='utf-8')
    def read(sql,params=()):
        enrollment.check_continuous(cfg)
        if budget.inspect()['automatic']-before>=60:raise PermissionError('PILOT_BATCH_LIMIT')
        bounded=validate_and_bound(sql,snapshot=snapshot,max_rows=20,max_length=12000)
        with sql_category('lookup'):result=execute_authorized(executor,snapshot,bounded,list(params))
        if not result.ok or result.truncated:raise PermissionError('RAG_SOURCE_NOT_VERIFIED')
        return result.rows
    class NoCloud:
        name='disabled'
        def chat(self,*a,**k):raise PermissionError('RAG_CLOUD_GENERATION_NOT_IN_THIS_BATCH')
    try:
        with manifest.transaction():
            enrollment.private_acl(root)
            state=manifest.read() if manifest.path.exists() else None
            if state is not None and any(state.get(k)!=cfg.get(k) for k in ('owner_sid','scope_hash','enrollment_id')):
                raise PermissionError('RAG_OWNER_OR_SCOPE_CHANGED')
            if state is None:
                seed=read('SELECT TOP 5 IncidentId,Title,Description,ModifiedOn FROM dbo.Incident ORDER BY CreatedOn DESC,IncidentId DESC')
                members=[str(row['IncidentId']) for row in seed]
                if len(members)!=len(set(members)):raise PermissionError('RAG_RECORD_ID_NOT_UNIQUE')
                state=dict(owner_sid=cfg['owner_sid'],scope_hash=cfg['scope_hash'],enrollment_id=cfg['enrollment_id'],members=members,fingerprints={})
            members=state['members']
            if not members:report['result']='NOT_RUN_NO_SOURCE_RECORD';save();return report
            if len(members)>5:raise PermissionError('RAG_MEMBERSHIP_INVALID')
            # Permission/absence/freshness proof occurs BEFORE vector retrieval.
            rows=read('SELECT TOP 5 IncidentId,Title,Description,ModifiedOn FROM dbo.Incident WHERE IncidentId IN ('+','.join('?' for _ in members)+') ORDER BY IncidentId',members)
            live={str(row['IncidentId']).lower():row for row in rows}
            embedder=EmbeddingProviderFactory(settings).create('local')
            store=ChromaVectorStore(str(root/'vectors'),'owner_ticket_pilot_v1')
            chunker=Chunker(settings.rag_sql_chunk_size,settings.rag_sql_chunk_overlap)
            pipeline=RAGPipeline(store,embedder,NoCloud(),chunker)
            def token(identifier):return hmac.new(cfg['trace_key'].encode(),('rag:'+identifier.lower()).encode(),hashlib.sha256).hexdigest()[:24]
            allowed=[];texts={};deleted=0;updated=0;note_reads=0
            service=CatalogIncidentSqlService(settings,snapshot,executor,'rag-pilot')
            for identifier in members:
                enrollment.check_continuous(cfg);file_id=token(identifier)
                row=live.get(identifier.lower())
                if row is None:
                    pipeline.delete_file(file_id);state['fingerprints'].pop(file_id,None);deleted+=1;continue
                note,_=service.get_latest_annotation_for_record(identifier,snapshot.entity_codes['incident']);note_reads+=1
                parts=[str(row.get('Title') or ''),str(row.get('Description') or '')]
                if note:parts.extend([str(note.get('Subject') or ''),str(note.get('NoteText') or '')])
                text=clean_text('\n'.join(parts)).strip()
                if not text:
                    pipeline.delete_file(file_id);state['fingerprints'].pop(file_id,None);continue
                if len(text)>100000:raise PermissionError('RAG_RECORD_TOO_LARGE')
                fingerprint=hashlib.sha256(text.encode()).hexdigest()
                if state['fingerprints'].get(file_id)!=fingerprint:
                    pipeline.delete_file(file_id)
                    pipeline.ingest_text(text,file_id,'authorized ticket text','crm')
                    state['fingerprints'][file_id]=fingerprint;updated+=1
                allowed.append(file_id);texts[file_id]=text
            manifest.write(state)
            if not allowed:report['result']='NOT_RUN_NO_TEXT';save();return report
            enrollment.check_continuous(cfg);enrollment.private_acl(root)
            # Self retrieval on actual indexed text, with exact allowed file IDs.
            from app.rag.clean import clean_text as rag_clean
            chunks=chunker.chunk(rag_clean(texts[allowed[0]]))
            sources=pipeline.retrieve(chunks[0].text,allowed,top_k=3)
            if any(source.get('metadata',{}).get('file_id') not in allowed for source in sources):raise PermissionError('RAG_SCOPE_LEAK')
            # Source access is checked again after embedding/retrieval latency.
            current=read('SELECT TOP 5 IncidentId FROM dbo.Incident WHERE IncidentId IN ('+','.join('?' for _ in members)+') ORDER BY IncidentId',members)
            if {str(row['IncidentId']).lower() for row in current}!=set(live):raise PermissionError('RAG_SOURCE_CHANGED_DURING_SEARCH')
            report.update(result='PASS_SCOPED_INDEX_AND_RETRIEVAL' if any(s.get('metadata',{}).get('file_id')==allowed[0] for s in sources) else 'FAIL_SELF_RETRIEVAL',
                members=len(members),visible=len(live),indexed_records=len(allowed),chunks=store.count(),retrieved=len(sources),
                embedding_dimension=embedder.info().get('dimension'),
                all_hits_authorized=True,updated=updated,removed_absent=deleted,latest_note_reads=note_reads,
                deletion_behavior='sync removes missing source members; actual CRM deletion not induced or observed',
                cloud_answer='BLOCKED_PROVIDER_429; no cloud call made',ui_integration='NOT_RUN; pilot CLI uses existing pipeline, owner runtime unchanged')
            save();return report
    except Exception as exc:
        code=str(exc) if re.fullmatch('[A-Z_]{1,80}',str(exc)) else type(exc).__name__
        report.update(result='BLOCKED',error_type=type(exc).__name__,code=code);save();return report
    finally:client.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',required=True);args=parser.parse_args()
    value=run(args.report)
    print(json.dumps({k:v for k,v in value.items() if k not in ('index_path',)},ensure_ascii=False))

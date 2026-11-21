from pathlib import Path
import sys,json,logging
from datetime import datetime,timezone
from dataclasses import replace
root=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');out=Path(__file__).parent
sys.path.insert(0,str(root/'backend'));logging.disable(logging.CRITICAL)
from app.sql_agent import owner_runtime as r,owner_enrollment as e
from app.sql_agent.catalog import catalog_coverage
from app.sql_agent.semantic_catalog import SemanticCatalogStore
cfg=r.load_config();e.check_continuous(cfg);base=e.restricted_snapshot();snap=SemanticCatalogStore(r.config_path().parent/'semantic-catalog',base).apply(base)
rows=[]
for item in catalog_coverage(snap)['items']:
 key=item['logical_name'];source=item['source'] or {}
 rows.append(dict(entity=key,physical=source.get('physical_name'),schema=source.get('schema'),object_kind=source.get('object_kind'),schema_evidence=item['schema_status'],metadata_source=item['evidence']['source'],
  active_catalog=item['runtime_connected'],approved_columns=len(item['approved_columns']),
  data_authorized=key in cfg['scope']['sources'],effective_select_checked=key in cfg['scope']['sources'],
  runtime_operations={'incident':'bounded list/count/row/current note/customer/owner','opportunity':'bounded list/count; observed status filters','lead':'bounded list/count; observed status filters','account':'exact resolver + bounded active list','annotation':'typed current-record latest note only','stringmap':'entity+attribute+value+language metadata','contact':'typed dependency only','systemuser':'dependency only'}.get(key,'inactive; metadata does not authorize data'),
  verified_live_object_or_column_refresh=key in ('incident','opportunity'),model_raw_record_columns=[]))
(out/'coverage-18.json').write_text(json.dumps(dict(utc=datetime.now(timezone.utc).isoformat(),scope_hash=cfg['scope_hash'],scope=list(cfg['scope']['sources']),rows=rows,record_acl='local owner + SQL column grant; not Dynamics per-user record ACL',financial='unknown / owner decision'),indent=2),encoding='utf-8')
print(json.dumps(dict(rows=len(rows),scope=list(cfg['scope']['sources']),authorization_mode=cfg['mode'],enabled=cfg['enabled'],usage=e.registered_budget(cfg).inspect()['attempts']),ensure_ascii=False))

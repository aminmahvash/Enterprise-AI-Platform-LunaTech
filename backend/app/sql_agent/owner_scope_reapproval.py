"""Interactive scope approvals bound to the immutable original DPAPI enrollment."""
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys

from app.sql_agent.sql_budget import BudgetStore, sql_category

APPROVAL = 'scope-approval.bin'
BASELINE = 'scope-baseline.json'


class ScopeError(PermissionError):
    pass


def normalize_confirmation(value):
    return value.translate(str.maketrans({'ي': 'ی', 'ك': 'ک', 'أ': 'ا'})).strip()


def sha(value):
    return hashlib.sha256(value).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2).encode('utf-8')


def write_bytes(path, payload):
    temporary = path.with_name('scope-' + secrets.token_hex(12) + '.tmp')
    try:
        with temporary.open('xb') as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def source_name(spec):
    return spec['schema'] + '.' + spec['physical_name']


def quote_identifier(name):
    return '[' + name.replace(']', ']]') + ']'


def parse_source(value):
    parts = value.split('.')
    if len(parts) != 2 or any(not part or len(part) > 128 or '\x00' in part for part in parts):
        raise ScopeError('نام منبع باید به شکل schema.table باشد.')
    if parts[1].casefold().endswith('base') or parts[1].casefold() in {'annotation', 'filteredannotation'}:
        raise ScopeError('منبع Base یا Annotation قابل بازتأیید نیست: ' + value)
    return tuple(parts)


def read_approval(folder, root_config):
    from app.sql_agent.owner_enrollment import private_acl
    from app.sql_agent.owner_runtime import owner_sid
    private_acl(folder)
    try:
        record = BudgetStore(folder / APPROVAL).read()
        if (record['version'] != 1 or record['owner_sid'] != owner_sid()
                or record['owner_sid'] != root_config['owner_sid']
                or record['owner_sha256'] != sha((folder / 'owner.bin').read_bytes())
                or record['baseline_sha256'] != sha((folder / BASELINE).read_bytes())
                or set(record['updates']) != {'scope_hash', 'review_hash', 'scope'}):
            raise ValueError()
        baseline = json.loads((folder / BASELINE).read_bytes())
        permitted = baseline['sources']
        if set(permitted) != set(record['sources']) or any(
                spec['schema'] != permitted[key]['schema']
                or spec['physical_name'] != permitted[key]['physical_name']
                or not set(spec['columns']) <= set(permitted[key]['columns'])
                for key, spec in record['sources'].items()):
            raise ValueError()
        return record
    except (KeyError, ValueError, TypeError, OSError, PermissionError):
        raise ScopeError('رکورد بازتأیید یا فایل دامنه معتبر نیست؛ خواندن متوقف شد.') from None


def effective_config(root_config, path):
    if not (path.parent / APPROVAL).exists():
        return root_config
    record = read_approval(path.parent, root_config)
    return {**root_config, **record['updates']}


def approved_snapshot(snapshot, baseline, restrict):
    from app.sql_agent.owner_enrollment import authorization_fingerprint
    from app.sql_agent.owner_runtime import config_path, load_root_config
    folder = config_path().parent
    record = read_approval(folder, load_root_config())
    original = restrict(snapshot, record['root_baseline'])
    if authorization_fingerprint(snapshot=original) != record['root_scope_hash']:
        raise ScopeError('دامنه یا سیاست مجوز اولیه تغییر کرده است.')
    if [{**edge, 'pilot_enabled': True} for edge in baseline['relationships']] != record['relationships']:
        raise ScopeError('رابطه‌های دامنه با مجوز بازتأیید سازگار نیست.')
    return replace(snapshot, sources=record['sources'], relationships=tuple(record['relationships']))


class ReaderMetadata:
    """Permission and column metadata only, on the verified Reader connection."""
    def __init__(self, client):
        self.client = client

    def inspect(self, full_name, requested=None):
        schema, table = parse_source(full_name)
        physical = quote_identifier(schema) + '.' + quote_identifier(table)
        with closing(self.client._connect()) as connection, closing(connection.cursor()) as cursor, sql_category('metadata'):
            rows = cursor.execute("""SELECT s.name, o.name, RTRIM(o.type), c.name, t.name, c.is_nullable,
                c.max_length, c.precision, c.scale
                FROM sys.objects o JOIN sys.schemas s ON s.schema_id=o.schema_id
                JOIN sys.columns c ON c.object_id=o.object_id JOIN sys.types t ON t.user_type_id=c.user_type_id
                WHERE s.name=? AND o.name=? AND o.type IN ('U','V') AND o.is_ms_shipped=0
                AND HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(o.name),
                    'OBJECT','SELECT',c.name,'COLUMN')=1 ORDER BY c.column_id""", (schema, table)).fetchall()
            if not rows:
                raise ScopeError('Reader ستون خوانایی برای این منبع ندارد: ' + full_name)
            available = {row[3]: dict(data_type=row[4], is_nullable=bool(row[5]), max_length=row[6],
                                     precision=row[7], scale=row[8]) for row in rows}
            selected = list(available) if requested is None else list(requested)
            if not selected or len(set(selected)) != len(selected) or set(selected) - available.keys():
                raise ScopeError('ستون خارج از مجوز Reader درخواست شده است: ' + full_name)
            projection = ', '.join(quote_identifier(name) for name in selected)
            statement = 'SELECT ' + projection + ' FROM ' + physical
            # SQL Server describes the approved projection without fetching records.
            keys = cursor.execute("""SELECT name, is_hidden FROM sys.dm_exec_describe_first_result_set(?,NULL,1)
                WHERE is_part_of_unique_key=1""", (statement,)).fetchall()
            identifier = ''
            if (len(keys) == 1 and not keys[0][1] and keys[0][0] in selected
                    and not available[keys[0][0]]['is_nullable']):
                identifier = keys[0][0]
            return dict(schema=rows[0][0], physical_name=rows[0][1], columns=selected, id_column=identifier,
                        column_metadata={name: available[name] for name in selected},
                        metadata_status='verified_visible_metadata', sql_object_kind=rows[0][2])


def changed_sources(before, after):
    old = {source_name(spec): spec for spec in before.values()}
    new = {source_name(spec): spec for spec in after.values()}
    changes = []
    for name in sorted(old.keys() | new.keys()):
        previous = set(old.get(name, {}).get('columns', ()))
        current = set(new.get(name, {}).get('columns', ()))
        added, removed = sorted(current - previous), sorted(previous - current)
        if added or removed:
            operation = 'افزودن منبع' if name not in old else 'حذف منبع' if name not in new else 'ویرایش ستون‌ها'
            changes.append(dict(source=name, operation=operation, added=added, removed=removed))
    return changes


def preview_changes(changes):
    for item in changes:
        print(item['operation'] + ' ' + item['source'])
        if item['added']:
            print('  افزودن ستون‌ها: ' + '، '.join(item['added']))
        if item['removed']:
            print('  حذف ستون‌ها: ' + '، '.join(item['removed']))


def verify_restored_permissions(metadata, before, after):
    sources = {source_name(spec): spec for spec in after.values()}
    for change in changed_sources(before, after):
        if change['added']:
            metadata.inspect(change['source'], sources[change['source']]['columns'])


def candidate_sources(snapshot, metadata, additions, removals, columns):
    from app.sql_agent.semantic_catalog import plain
    sources = plain(snapshot.sources)
    index = {source_name(spec).casefold(): key for key, spec in sources.items()}
    selected = {}
    for value in columns:
        parts = value.split('.')
        if len(parts) != 3 or not parts[2]:
            raise ScopeError('نام ستون باید به شکل schema.table.column باشد.')
        selected.setdefault('.'.join(parts[:2]).casefold(), []).append(parts[2])
    if selected.keys() - {name.casefold() for name in additions}:
        raise ScopeError('انتخاب ستون فقط برای منابع بخش افزودن پذیرفته می‌شود.')
    if {name.casefold() for name in additions} & {name.casefold() for name in removals}:
        raise ScopeError('افزودن و حذف هم‌زمان یک منبع معتبر نیست.')
    for name in removals:
        parse_source(name)
        key = index.get(name.casefold())
        if key is None:
            raise ScopeError('منبع در دامنهٔ فعلی نیست: ' + name)
        del sources[key]
    for name in additions:
        spec = metadata.inspect(name, selected.get(name.casefold()))
        key = index.get(name.casefold())
        if key is None:
            # A stable, collision-free catalog key, independent of business meanings.
            key = 'scope_' + sha(source_name(spec).casefold().encode())[:20]
        sources[key] = {**sources.get(key, {}), **spec}
    return sources


def _commit(folder, config, snapshot, sources, *, action, restored_baseline=None,
            restored_approval=None, restored_updates=None):
    from app.sql_agent.owner_enrollment import authorization_fingerprint, digest, protect_folder, registered_budget
    from app.sql_agent.owner_runtime import load_root_config
    from app.sql_agent.semantic_catalog import plain
    original = load_root_config()
    current_record = read_approval(folder, original) if (folder / APPROVAL).exists() else None
    relationships = [plain(edge) for edge in snapshot.relationships
                     if edge['from'] in sources and edge['to'] in sources
                     and edge['from_column'] in sources[edge['from']]['columns']
                     and edge['to_column'] in sources[edge['to']]['columns']]
    proposed = replace(snapshot, sources=sources, relationships=tuple(relationships))
    scope_hash = authorization_fingerprint(snapshot=proposed)
    scope = {**config['scope'], 'scope_hash': scope_hash,
             'sources': {key: {field: spec[field] for field in ('schema', 'physical_name', 'columns')}
                         for key, spec in sources.items()}, 'relationships': relationships}
    updates = dict(scope_hash=scope_hash, scope=scope, review_hash=digest(scope))
    if restored_updates is not None:
        if scope_hash != restored_updates['scope_hash']:
            raise ScopeError('سیاست فعلی با مجوز نسخهٔ پشتیبان سازگار نیست.')
        updates = restored_updates
    baseline = {**json.loads((folder / BASELINE).read_bytes()),
                'sources': {key: {field: spec[field] for field in ('schema', 'physical_name', 'columns')}
                            for key, spec in sources.items()}, 'relationships': relationships}
    baseline_bytes = encode(baseline) if restored_baseline is None else restored_baseline
    rid = secrets.token_hex(12)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    audit = dict(utc=datetime.now(timezone.utc).isoformat(), request_id=rid, action=action,
                 changes=changed_sources(snapshot.sources, sources))
    root_baseline = current_record['root_baseline'] if current_record else json.loads((folder / BASELINE).read_bytes())
    record = dict(version=1, owner_sid=original['owner_sid'], owner_sha256=sha((folder / 'owner.bin').read_bytes()),
                  baseline_sha256=sha(baseline_bytes), root_scope_hash=original['scope_hash'],
                  root_baseline=root_baseline, sources=sources, relationships=relationships, updates=updates, audit=audit)
    budget = registered_budget(config)
    ledger = budget.store
    approval = BudgetStore(folder / APPROVAL)
    with ledger.transaction():
        state = budget._checked(ledger.read())
        if state['scope_hash'] != config['scope_hash'] or state['enrollment_id'] != config['enrollment_id']:
            raise ScopeError('مجوز یا شمارندهٔ فعلی تغییر کرده است؛ دوباره بررسی کنید.')
        backup = folder / 'scope-backups' / (stamp + '-' + rid)
        protect_folder(backup)
        originals = {BASELINE: (folder / BASELINE).read_bytes(),
                     APPROVAL: (folder / APPROVAL).read_bytes() if (folder / APPROVAL).exists() else None,
                     ledger.path.name: ledger.path.read_bytes()}
        for name, payload in {**originals, 'owner.bin': (folder / 'owner.bin').read_bytes()}.items():
            if payload is not None:
                write_bytes(backup / name, payload)
        BudgetStore(backup / 'manifest.bin').write(dict(version=1, owner_sha256=record['owner_sha256'],
            files={name: sha(value) if value is not None else None for name, value in originals.items()},
            sources=plain(snapshot.sources), config_updates={key: config[key] for key in ('scope_hash', 'scope', 'review_hash')},
            audit=audit))
        try:
            write_bytes(folder / BASELINE, baseline_bytes)
            ledger.write({**state, 'scope_hash': scope_hash})
            if action == 'restore-scope':
                if restored_approval is None:
                    approval.path.unlink(missing_ok=True)
                else:
                    write_bytes(approval.path, restored_approval)
            else:
                approval.write(record)
            audit_folder = folder / 'scope-audit'
            protect_folder(audit_folder)
            write_bytes(audit_folder / (stamp + '-' + rid + '.jsonl'), encode(audit).replace(b'\n', b'') + b'\n')
        except BaseException:
            for name, payload in originals.items():
                if payload is None:
                    (folder / name).unlink(missing_ok=True)
                else:
                    write_bytes(folder / name, payload)
            raise
    return rid


def interactive(action, *, additions=(), removals=(), columns=(), metadata=None):
    from app.sql_agent.owner_enrollment import check_continuous, private_acl, restricted_snapshot
    from app.sql_agent.owner_runtime import config_path, load_config
    folder = config_path().parent
    rid = secrets.token_hex(12)
    try:
        if not sys.stdin.isatty():
            raise ScopeError('این فرمان فقط در ترمینال تعاملی مالک اجرا می‌شود.')
        private_acl(folder)
        config = load_config()
        check_continuous(config)
        snapshot = restricted_snapshot()
        if metadata is None:
            from app.core.config import get_settings
            from app.sql_agent.owner_runtime import OwnerReadOnlyClient, fingerprint
            from app.sql_agent.owner_enrollment import registered_budget
            settings = get_settings()
            if fingerprint(settings.sql_agent_readonly_dsn) != config['dsn_hash']:
                raise ScopeError('اتصال Reader با ثبت اولیه یکسان نیست.')
            with closing(OwnerReadOnlyClient(settings, None, budget=registered_budget(config))) as client:
                return interactive(action, additions=additions, removals=removals, columns=columns,
                                   metadata=ReaderMetadata(client))
        restored_baseline = None
        restored_approval = None
        restored_updates = None
        if action == 'restore-scope':
            if additions or removals or columns:
                raise ScopeError('فرمان بازگشت ورودی افزودن یا حذف ندارد.')
            candidates = sorted((folder / 'scope-backups').glob('*/manifest.bin'))
            if not candidates:
                raise ScopeError('نسخهٔ پشتیبان دامنه موجود نیست.')
            backup = candidates[-1].parent
            manifest = BudgetStore(backup / 'manifest.bin').read()
            if (manifest['owner_sha256'] != sha((folder / 'owner.bin').read_bytes())
                    or manifest['owner_sha256'] != sha((backup / 'owner.bin').read_bytes())):
                raise ScopeError('مجوز یا هویت مالک با نسخهٔ پشتیبان یکسان نیست.')
            allowed_files = {BASELINE, APPROVAL, 'sql-budget-' + config['enrollment_id'] + '.bin'}
            if set(manifest['files']) != allowed_files:
                raise ScopeError('فهرست فایل‌های نسخهٔ پشتیبان معتبر نیست.')
            for name, expected in manifest['files'].items():
                if expected is not None and sha((backup / name).read_bytes()) != expected:
                    raise ScopeError('نسخهٔ پشتیبان دستکاری شده است.')
            sources = manifest['sources']
            restored_baseline = (backup / BASELINE).read_bytes()
            restored_approval = (backup / APPROVAL).read_bytes() if manifest['files'][APPROVAL] is not None else None
            restored_updates = manifest['config_updates']
            verify_restored_permissions(metadata, snapshot.sources, sources)
        elif action == 'reapprove-scope':
            if not additions and not removals:
                raise ScopeError('حداقل یک منبع برای افزودن یا حذف مشخص کنید.')
            sources = candidate_sources(snapshot, metadata, additions, removals, columns)
        else:
            raise ScopeError('زیرفرمان مالک معتبر نیست.')
        changes = changed_sources(snapshot.sources, sources)
        if not changes:
            raise ScopeError('دامنهٔ درخواستی تغییری با دامنهٔ فعلی ندارد.')
        # Validate policy compatibility before asking the owner to confirm.
        from app.sql_agent.owner_enrollment import authorization_fingerprint
        relations = tuple(edge for edge in snapshot.relationships if edge['from'] in sources and edge['to'] in sources)
        authorization_fingerprint(snapshot=replace(snapshot, sources=sources, relationships=relations))
        preview_changes(changes)
        if normalize_confirmation(input('برای ثبت همین اختلاف، کلمهٔ «تأیید» را تایپ کنید: ')) != normalize_confirmation('تأیید'):
            raise ScopeError('تأیید تایپی دریافت نشد؛ دامنه ثبت نشد.')
        with BudgetStore(folder / 'scope-reapproval-lock.bin').transaction():
            if load_config() != config:
                raise ScopeError('مجوز هم‌زمان تغییر کرده است؛ دوباره بررسی کنید.')
            check_continuous(config)
            if action == 'reapprove-scope':
                checked = candidate_sources(snapshot, metadata, additions, removals, columns)
                if checked != sources:
                    raise ScopeError('مجوز Reader یا متادیتا پس از نمایش اختلاف تغییر کرد.')
            else:
                verify_restored_permissions(metadata, snapshot.sources, sources)
            rid = _commit(folder, config, snapshot, sources, action=action, restored_baseline=restored_baseline,
                          restored_approval=restored_approval, restored_updates=restored_updates)
        print('دامنه ثبت شد. برای اعمال تغییر، 18004 را ری‌استارت کنید. کد پیگیری ' + rid)
        return 0
    except KeyboardInterrupt:
        print('فرمان با درخواست کاربر لغو شد. کد پیگیری ' + rid)
        return 130
    except Exception as error:
        message = str(error) if isinstance(error, ScopeError) else 'هویت DPAPI مالک، مجوز Reader یا سازگاری دامنه تأیید نشد.'
        print(message + ' · کد پیگیری ' + rid)
        return 1

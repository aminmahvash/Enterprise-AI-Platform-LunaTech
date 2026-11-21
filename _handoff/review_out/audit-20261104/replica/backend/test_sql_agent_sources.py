"""Catalog/config tests read only catalog JSON and temporary synthetic config."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / '.venv/Lib/site-packages')]
from app.sql_agent import catalog


class SourceContract(unittest.TestCase):
    def test_personal_grant_is_expiring_catalog_bound_and_does_not_widen(self):
        from dataclasses import replace
        from datetime import datetime, timedelta, timezone
        snapshot = catalog.get_active_sources()
        with self.assertRaises(catalog.SqlAccessDenied):
            catalog.require_pilot_data_access(snapshot)
        grant = catalog.PersonalSqlGrant('LunaGroup_MSCRM', snapshot.catalog_version,
            tuple((f"{s['schema']}.{s['physical_name']}",tuple(s['columns'])) for s in snapshot.sources.values()),
            datetime.now(timezone.utc)+timedelta(minutes=1))
        approved = replace(snapshot,access_grant=grant)
        catalog.require_pilot_data_access(approved)
        for bad in [replace(grant,expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)),
                    replace(grant,database='OTHER'),replace(grant,catalog_version='OTHER'),
                    replace(grant,sources=())]:
            with self.subTest(grant=bad.database),self.assertRaises(catalog.SqlAccessDenied):
                catalog.require_pilot_data_access(replace(snapshot,access_grant=bad))
        with self.assertRaises(TypeError):
            approved.sources['account']['columns'][0]='Other'

    def test_metadata_only_entities_are_not_executable_sources(self):
        from copy import deepcopy
        base = deepcopy(catalog.load_catalog())
        base['metadata_only_entities']={'email':{'enabled':True,'physical_name':'Email','columns':['Subject']}}
        with patch.object(catalog,'load_catalog',return_value=base):
            snapshot=catalog.get_active_sources()
        self.assertNotIn('email',snapshot.sources)
        self.assertEqual(set(snapshot.sources),set(base['tables']))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'selection.json'
        p = patch.object(catalog, '_CONFIG_PATH', self.path)
        p.start()
        self.addCleanup(p.stop)

    def write(self, sources):
        self.path.write_text(json.dumps({'sources': sources}), encoding='utf-8')

    def test_missing_empty_null_and_columns(self):
        snapshot = catalog.get_active_sources()
        self.assertFalse(snapshot.relationships)
        self.assertEqual(set(snapshot.sources), set(catalog.table_names()))
        self.write({})
        self.assertFalse(catalog.get_active_sources().sources)
        for cols in [None, [], ['name', 'NOT_A_COLUMN']]:
            self.write({'account': {'enabled': True, 'columns': cols}})
            active = catalog.get_active_sources().sources['account']
            self.assertEqual(list(active['columns']), catalog.table_columns('account') if cols is None else ([] if not cols else ['Name']))
            if cols is not None:
                self.assertEqual(active['id_column'], '')

    def test_unknown_disabled_and_invalid(self):
        self.write({'unknown': {'enabled': True, 'columns': None}, 'account': {'enabled': False, 'columns': None}})
        self.assertFalse(catalog.get_active_sources().sources)
        for raw in ['null', '[]', '{', '{"sources":[]}',
                    '{"sources":{"unknown":{"enabled":1,"columns":null}}}',
                    '{"sources":{"account":{"enabled":true}}}',
                    '{"sources":{"account":{"enabled":true,"columns":[1]}}}',
                    '{"sources":{},"extra":true}', '{"sources":{},"sources":{}}']:
            self.path.write_text(raw, encoding='utf-8')
            with self.subTest(raw=raw), self.assertRaises(catalog.CatalogConfigError):
                catalog.get_active_sources()

    def test_read_error_immutable_and_relations(self):
        original = {'account': {'columns': ['AccountId']}}
        detached = catalog.ActiveSourcesSnapshot(original, ())
        original['account']['columns'].append('Name')
        self.assertEqual(detached.sources['account']['columns'], ('AccountId',))
        snapshot = catalog.get_active_sources()
        with self.assertRaises(TypeError):
            snapshot.sources['account']['columns'] = ()
        synthetic = catalog.ActiveSourcesSnapshot(snapshot.sources, (
            dict(catalog.relationships()[0], pilot_enabled=True),))
        with self.assertRaises(TypeError):
            synthetic.relationships[0]['polymorphic']['to_type_value'] = '999'
        self.write({'incident': {'enabled': True, 'columns': ['IncidentId']},
                    'annotation': {'enabled': True, 'columns': ['ObjectId']}})
        self.assertFalse(catalog.get_active_sources().relationships)
        with patch.object(Path, 'open', side_effect=PermissionError('synthetic')):
            with self.assertRaises(catalog.CatalogConfigError):
                catalog.get_active_sources()

    def test_removed_columns_and_disabled_relationships_cannot_be_reenabled(self):
        self.write({'opportunity': {'enabled': True, 'columns': ['CloseBy', 'OwnerIdName', 'Name']}})
        snapshot = catalog.get_active_sources()
        self.assertEqual(snapshot.sources['opportunity']['columns'], ('Name',))
        self.assertFalse(catalog.ActiveSourcesSnapshot(snapshot.sources, catalog.relationships()).relationships)
        legacy = dict(catalog.relationships()[0])
        legacy.pop('pilot_enabled')
        self.assertFalse(catalog.ActiveSourcesSnapshot(snapshot.sources, (legacy,)).relationships)

    def test_catalog_reload_validation_and_metadata_minimization(self):
        base_path = self.path.with_name('catalog.json')
        base = {'database':'synthetic','catalog_version':'v1','tables':{'account':{
            'physical_name':'Account','id_column':'AccountId','columns':['AccountId','Name']}}}
        base_path.write_text(json.dumps(base),encoding='utf-8')
        with patch.object(catalog,'_CATALOG_PATH',base_path):
            old = catalog.get_active_sources()
            base['catalog_version'] = 'v2'
            base['tables']['account']['columns'] = ['AccountId']
            base_path.write_text(json.dumps(base),encoding='utf-8')
            new = catalog.get_active_sources()
            self.assertEqual(old.catalog_version,'v1')
            self.assertEqual(old.sources['account']['columns'],('AccountId','Name'))
            self.assertEqual(new.catalog_version,'v2')
            self.assertEqual(new.sources['account']['columns'],('AccountId',))
            for raw in ['{}','{','{"tables":{},"database":"synthetic"}']:
                base_path.write_text(raw,encoding='utf-8')
                with self.assertRaises(catalog.CatalogConfigError):
                    catalog.get_active_sources()
            base_path.unlink()
            with self.assertRaises(catalog.CatalogConfigError):
                catalog.get_active_sources()
        self.write({'account':{'enabled':True,'columns':['Name']}})
        snap = catalog.get_active_sources()
        self.assertEqual(set(snap.sources['account']['column_metadata']),{'Name'})

    def test_installation_selection_cannot_enable_unverified_source(self):
        base = {'database':'synthetic','metadata_checked_at':'fixed','tables':{'account':{
            'physical_name':'Account','columns':['Name'],'enabled':False,'metadata_status':'unconfirmed'}}}
        base_path = self.path.with_name('catalog.json')
        base_path.write_text(json.dumps(base),encoding='utf-8')
        self.write({'account':{'enabled':True,'columns':None}})
        with patch.object(catalog,'_CATALOG_PATH',base_path):
            self.assertFalse(catalog.get_active_sources().sources)
            base['tables']['account']['enabled'] = True
            base_path.write_text(json.dumps(base),encoding='utf-8')
            with self.assertRaises(catalog.CatalogConfigError):
                catalog.get_active_sources()


if __name__ == '__main__':
    unittest.main()

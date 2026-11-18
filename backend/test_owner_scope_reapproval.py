"""Owner scope changes use synthetic metadata and real DPAPI in temporary folders."""
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from app.sql_agent import owner_enrollment as enrollment, owner_runtime as runtime
from app.sql_agent.owner_scope_reapproval import (
    APPROVAL, ReaderMetadata, ScopeError, candidate_sources, interactive,
)
from app.sql_agent.semantic_catalog import SemanticCatalogStore, plain
from app.sql_agent.sql_budget import BudgetStore, SqlBudget


class FixtureConsole(StringIO):
    def reconfigure(self, **kwargs):
        pass


class FixtureReader:
    def __init__(self):
        self.allowed = ['RecordId', 'Title']

    def inspect(self, name, requested=None):
        from app.sql_agent.owner_scope_reapproval import parse_source
        schema, table = parse_source(name)
        selected = self.allowed if requested is None else requested
        if not set(selected) <= set(self.allowed):
            raise ScopeError('ستون بدون مجوز در fixture')
        return dict(schema=schema, physical_name=table, columns=list(selected), id_column='RecordId',
                    metadata_status='verified_visible_metadata', sql_object_kind='V',
                    column_metadata={name: dict(data_type='nvarchar', is_nullable=False) for name in selected})


@skipUnless(os.name == 'nt', 'Windows DPAPI is required')
class ScopeReapprovalTest(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='lunatech-scope-fixture-')
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.assertEqual(self.folder.resolve().parent, Path(tempfile.gettempdir()).resolve())
        # Python's Windows temp directory grants OWNER RIGHTS explicitly. The
        # production ACL contract uses the owner's SID instead, even in fixtures.
        subprocess.run(['icacls', str(self.folder), '/remove:g', '*S-1-3-4'],
                       check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        root = Path(__file__).parent
        for item in ('schema_catalog.json', 'sql_sources_config.json'):
            path = root / 'app' / item
            if path.exists():
                (self.folder / item).write_bytes(path.read_bytes())
        (self.folder / 'scope-baseline.json').write_bytes(enrollment.BASELINE.read_bytes())
        self.environment = patch.dict(os.environ, {'LUNATECH_OWNER_STATE_DIR': str(self.folder)})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        enrollment.protect_folder(self.folder)
        snapshot = enrollment.restricted_snapshot()
        SemanticCatalogStore(self.folder / 'semantic-catalog', snapshot)
        scope_hash = enrollment.authorization_fingerprint()
        scope = dict(scope_hash=scope_hash, provider=dict(policy='existing_minimal_payload_no_crm'),
                     sources=plain(snapshot.sources))
        self.config = dict(schema_version=3, mode='continuous', enabled=True, owner_sid=runtime.owner_sid(),
                           enrollment_id='a' * 32, scope_hash=scope_hash, scope=scope,
                           review_hash=enrollment.digest(scope), dsn_hash=runtime.fingerprint('fixture-dsn'), profile_hash='fixture-profile',
                           profile_owner='fixture:owner', cloud_policy='existing_minimal_payload_no_crm')
        BudgetStore(self.folder / 'owner.bin').write(self.config)
        budget = SqlBudget(BudgetStore(self.folder / ('sql-budget-' + 'a' * 32 + '.bin')),
                           'a' * 32, scope_hash, continuous=True)
        budget.initialize_continuous(datetime.now(timezone.utc), create=True)
        budget.activate()
        budget.reserve(category='metadata')
        self.reader = FixtureReader()
        self.original_owner = (self.folder / 'owner.bin').read_bytes()
        self.original_baseline = (self.folder / 'scope-baseline.json').read_bytes()

    def command(self, action='reapprove-scope', confirmation='تأیید', **kwargs):
        output = StringIO()
        with patch('sys.stdin.isatty', return_value=True), patch('builtins.input', return_value=confirmation), redirect_stdout(output):
            result = interactive(action, metadata=self.reader, **kwargs)
        self.output = output.getvalue()
        return result

    def assert_original(self):
        self.assertEqual((self.folder / 'owner.bin').read_bytes(), self.original_owner)
        self.assertEqual((self.folder / 'scope-baseline.json').read_bytes(), self.original_baseline)
        self.assertFalse((self.folder / APPROVAL).exists())

    def test_addition_is_approved_by_the_same_snapshot_and_restore_preserves_root(self):
        self.assertEqual(self.command(additions=['dbo.FixtureView']), 0, self.output)
        snapshot = enrollment.restricted_snapshot()
        self.assertTrue(any(spec['physical_name'] == 'FixtureView' for spec in snapshot.sources.values()))
        from app.text2sql.schema_manager import SchemaManager
        metadata = Mock()
        metadata.discover.return_value = {'items': [{'schema': 'dbo', 'name': 'FixtureView'}]}
        manager = object.__new__(SchemaManager)
        manager.metadata, manager.snapshot = metadata, snapshot
        manager.state = lambda: {'sources': []}
        self.assertTrue(manager.discover('', 0, 20, 'fixture')['items'][0]['approved'])
        effective = runtime.load_config()
        self.assertNotEqual(effective['scope_hash'], self.config['scope_hash'])
        enrollment.check_continuous(effective)
        self.assertEqual(enrollment.registered_budget(effective).inspect()['automatic'], 1)
        self.assertEqual((self.folder / 'owner.bin').read_bytes(), self.original_owner)
        self.assertEqual(self.command('restore-scope'), 0, self.output)
        self.assertEqual((self.folder / 'scope-baseline.json').read_bytes(), self.original_baseline)
        self.assertEqual((self.folder / 'owner.bin').read_bytes(), self.original_owner)
        self.assertFalse((self.folder / APPROVAL).exists())
        restored = runtime.load_config()
        self.assertEqual(restored['scope_hash'], self.config['scope_hash'])
        self.assertEqual(enrollment.registered_budget(restored).inspect()['automatic'], 1)
        self.assertFalse(any(spec['physical_name'] == 'FixtureView' for spec in enrollment.restricted_snapshot().sources.values()))

    def test_actual_command_entry_adds_and_restores_only_the_fixture(self):
        import run_owner_pilot
        for action, values in (('reapprove-scope', ['--add', 'dbo.FixtureView']), ('restore-scope', [])):
            args = ['run_owner_pilot.py', '--configure-owner', '--port', '18004', action, *values]
            with patch('sys.argv', args), patch('os.chdir'), patch('sys.stdin.isatty', return_value=True), patch(
                    'builtins.input', return_value='تأیید'), patch('app.core.config.get_settings', return_value=SimpleNamespace(
                        sql_agent_readonly_dsn='fixture-dsn')), patch.object(runtime, 'OwnerReadOnlyClient'), patch(
                    'app.sql_agent.owner_scope_reapproval.ReaderMetadata', return_value=self.reader), redirect_stdout(FixtureConsole()):
                with self.assertRaises(SystemExit) as result:
                    run_owner_pilot.main()
                self.assertEqual(result.exception.code, 0)
        self.assertEqual((self.folder / 'scope-baseline.json').read_bytes(), self.original_baseline)
        self.assertEqual((self.folder / 'owner.bin').read_bytes(), self.original_owner)

    def test_base_and_annotation_inputs_are_rejected(self):
        for name in ('dbo.FixtureBase', 'dbo.Annotation', 'dbo.FilteredAnnotation'):
            self.assertEqual(self.command(additions=[name]), 1)
            self.assert_original()

    def test_removal_and_restore_preserve_consumed_attempts(self):
        self.assertEqual(self.command(additions=['dbo.FixtureView']), 0)
        sealed_permission = (self.folder / APPROVAL).read_bytes()
        budget = enrollment.registered_budget(runtime.load_config())
        budget.reserve(category='reference')
        self.assertEqual(self.command(removals=['dbo.FixtureView']), 0, self.output)
        self.assertEqual(self.command('restore-scope'), 0, self.output)
        self.assertEqual((self.folder / APPROVAL).read_bytes(), sealed_permission)
        self.assertTrue(any(spec['physical_name'] == 'FixtureView' for spec in enrollment.restricted_snapshot().sources.values()))
        self.assertEqual(enrollment.registered_budget(runtime.load_config()).inspect()['automatic'], 2)
        audit_files = list((self.folder / 'scope-audit').glob('*.jsonl'))
        self.assertEqual(len(audit_files), 3)
        for file in audit_files:
            document = json.loads(file.read_text(encoding='utf-8'))
            self.assertTrue(document['utc'])
            self.assertTrue(document['request_id'])
            self.assertTrue(document['changes'])

    def test_restore_requires_typed_confirmation_and_checks_backup_contents(self):
        self.assertEqual(self.command(additions=['dbo.FixtureView']), 0)
        before = (self.folder / 'scope-baseline.json').read_bytes()
        self.assertEqual(self.command('restore-scope', confirmation=''), 1)
        self.assertEqual((self.folder / 'scope-baseline.json').read_bytes(), before)
        backup = next((self.folder / 'scope-backups').glob('*/scope-baseline.json'))
        backup.write_bytes(backup.read_bytes() + b' ')
        self.assertEqual(self.command('restore-scope'), 1)
        self.assertEqual((self.folder / 'scope-baseline.json').read_bytes(), before)

    def test_restore_rejects_columns_that_reader_can_no_longer_select(self):
        self.assertEqual(self.command(additions=['dbo.FixtureView']), 0)
        self.assertEqual(self.command(removals=['dbo.FixtureView']), 0)
        before = (self.folder / 'scope-baseline.json').read_bytes()
        self.reader.allowed = ['RecordId']
        self.assertEqual(self.command('restore-scope'), 1)
        self.assertEqual((self.folder / 'scope-baseline.json').read_bytes(), before)

    def test_unreadable_requested_column_is_rejected(self):
        self.assertEqual(self.command(additions=['dbo.FixtureView'], columns=['dbo.FixtureView.Secret']), 1)
        self.assert_original()

    def test_wrong_owner_identity_is_rejected(self):
        with patch.object(runtime, 'owner_sid', return_value='S-1-5-21-999'):
            self.assertEqual(self.command(additions=['dbo.FixtureView']), 1)
        self.assert_original()

    def test_missing_typed_confirmation_does_not_write(self):
        for value in ('', 'yes', 'لغو'):
            self.assertEqual(self.command(additions=['dbo.FixtureView'], confirmation=value), 1)
            self.assert_original()

    def test_noninteractive_invocation_does_not_ask_for_confirmation(self):
        with patch('sys.stdin.isatty', return_value=False), patch('builtins.input') as ask, redirect_stdout(StringIO()):
            self.assertEqual(interactive('reapprove-scope', additions=['dbo.FixtureView'], metadata=self.reader), 1)
        ask.assert_not_called()
        self.assert_original()

    def test_permission_revoked_while_owner_reviews_is_rejected(self):
        def revoke(_):
            self.reader.allowed = ['RecordId']
            return 'تأیید'
        with patch('sys.stdin.isatty', return_value=True), patch('builtins.input', side_effect=revoke), redirect_stdout(StringIO()):
            self.assertEqual(interactive('reapprove-scope', additions=['dbo.FixtureView'], metadata=self.reader), 1)
        self.assert_original()

    def test_modified_baseline_and_modified_dpapi_approval_fail_closed(self):
        self.assertEqual(self.command(additions=['dbo.FixtureView']), 0)
        baseline = self.folder / 'scope-baseline.json'
        original = baseline.read_bytes()
        baseline.write_bytes(original + b' ')
        with self.assertRaises(PermissionError):
            runtime.load_config()
        baseline.write_bytes(original)
        sealed = self.folder / APPROVAL
        value = bytearray(sealed.read_bytes())
        value[-1] ^= 1
        sealed.write_bytes(value)
        with self.assertRaises(PermissionError):
            runtime.load_config()

    def test_raw_catalog_change_remains_rejected_after_approval(self):
        from app.sql_agent.catalog import CatalogConfigError
        self.assertEqual(self.command(additions=['dbo.FixtureView']), 0)
        snapshot = __import__('app.sql_agent.catalog', fromlist=['get_active_sources']).get_active_sources()
        sources = plain(snapshot.sources)
        sources['incident']['columns'].append('Unapproved')
        with patch('app.sql_agent.catalog.get_active_sources', return_value=replace(snapshot, sources=sources)):
            with self.assertRaises((PermissionError, CatalogConfigError)):
                enrollment.check_continuous(runtime.load_config())

    def test_failed_publication_restores_files_and_budget(self):
        original_write = BudgetStore.write
        def fail(store, value):
            if store.path.name == APPROVAL:
                raise OSError('synthetic atomic write failure')
            return original_write(store, value)
        with patch.object(BudgetStore, 'write', new=fail):
            self.assertEqual(self.command(additions=['dbo.FixtureView']), 1)
        self.assert_original()
        self.assertEqual(enrollment.registered_budget(runtime.load_config()).inspect()['automatic'], 1)

    def test_configure_continuous_keeps_rejecting_a_changed_scope(self):
        with patch.object(enrollment, 'review_document', return_value=({'scope_hash': 'changed'}, {}, None)):
            with self.assertRaisesRegex(PermissionError, 'OWNER_SCOPE_REAPPROVAL_REQUIRED'):
                enrollment.configure_continuous()


class ReaderPermissionTest(TestCase):
    def test_permissions_are_checked_for_all_columns_in_one_reader_statement(self):
        cursor = Mock()
        cursor.execute.return_value = cursor
        cursor.fetchall.side_effect = [[('dbo', 'FixtureView', 'V', 'RecordId', 'uniqueidentifier', 0, 16, 0, 0)],
                                      [('RecordId', False)]]
        connection = Mock()
        connection.cursor.return_value = cursor
        client = Mock()
        client._connect.return_value = connection
        metadata = ReaderMetadata(client)
        self.assertEqual(metadata.inspect('dbo.FixtureView')['columns'], ['RecordId'])
        permission_sql = cursor.execute.call_args_list[0].args[0]
        self.assertIn("'OBJECT','SELECT',c.name,'COLUMN'", permission_sql)
        self.assertEqual(cursor.execute.call_count, 2)
        cursor.fetchall.side_effect = [[('dbo', 'FixtureView', 'V', 'RecordId', 'uniqueidentifier', 0, 16, 0, 0)]]
        with self.assertRaises(ScopeError):
            metadata.inspect('dbo.FixtureView', ['DeniedColumn'])

    def test_unreadable_object_is_rejected_without_describing_records(self):
        cursor = Mock()
        cursor.execute.return_value = cursor
        cursor.fetchall.return_value = []
        client = Mock()
        client._connect.return_value.cursor.return_value = cursor
        with self.assertRaises(ScopeError):
            ReaderMetadata(client).inspect('dbo.Unreadable')
        self.assertEqual(cursor.execute.call_count, 1)

    def test_hidden_part_of_composite_key_is_not_claimed_as_a_single_key(self):
        cursor = Mock()
        cursor.execute.return_value = cursor
        cursor.fetchall.side_effect = [[('dbo', 'FixtureView', 'V', 'PartOne', 'int', 0, 4, 10, 0)],
                                      [('PartOne', False), ('PartTwo', True)]]
        client = Mock()
        client._connect.return_value.cursor.return_value = cursor
        self.assertEqual(ReaderMetadata(client).inspect('dbo.FixtureView')['id_column'], '')


class ScopeCommandLineTest(TestCase):
    def test_confirmation_normalizes_only_the_requested_characters(self):
        from app.sql_agent.owner_scope_reapproval import normalize_confirmation
        expected = normalize_confirmation('تأیید')
        for value in ('تأييد', ' تایید ', 'تایيد'):
            self.assertEqual(normalize_confirmation(value), expected)
        for value in ('لغو', 'yes', 'تأیید کن', 'تأیید\nتأیید', 'تا یید'):
            self.assertNotEqual(normalize_confirmation(value), expected)
        self.assertEqual(normalize_confirmation(' ك ي أ '), 'ک ی ا')

    def test_commands_dispatch_through_configure_owner_only(self):
        import run_owner_pilot
        from contextlib import redirect_stderr
        for action in ('reapprove-scope', 'restore-scope'):
            args = ['run_owner_pilot.py', '--configure-owner', '--port', '18004', action]
            with patch('sys.argv', args), patch('os.chdir'), patch(
                    'app.sql_agent.owner_scope_reapproval.interactive', return_value=0) as command:
                with self.assertRaises(SystemExit) as result:
                    run_owner_pilot.main()
                self.assertEqual(result.exception.code, 0)
                self.assertEqual(command.call_args.args, (action,))
            for invalid in (args + ['--yes'], [value for value in args if value != '--configure-owner']):
                with patch('sys.argv', invalid), patch('os.chdir'), redirect_stderr(StringIO()), patch(
                        'app.sql_agent.owner_scope_reapproval.interactive') as command:
                    with self.assertRaises(SystemExit) as result:
                        run_owner_pilot.main()
                    self.assertEqual(result.exception.code, 2)
                    command.assert_not_called()

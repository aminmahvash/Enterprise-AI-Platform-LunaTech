"""Offline diagnostics: real client/executor, synthetic driver and guarded imports.

The existing bootstrap blocks .env, settings discovery, DB and service sockets.
No production identity or database permissions are established by these tests.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_model_selection_contract as isolation

import ast
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext, redirect_stderr, redirect_stdout
import io
import json
import logging
from logging.handlers import RotatingFileHandler
import subprocess
import tempfile
from threading import Barrier
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app.sql import client as client_module
from app.sql.client import SqlClient, SqlAgentReadOnlyClient
from app.sql_agent import trace
from app.sql_agent.executor import SqlExecutor

SECRET = 'PRIVATE_SENTINEL_CONNECTION_SQL_PARAM_ROW'
RID_A = '11111111-1111-4111-8111-111111111111'
RID_B = '22222222-2222-4222-8222-222222222222'
FIELDS = {'event', 'request_id', 'stage', 'error_type', 'sqlstate', 'native_code'}


class DriverError(Exception):
    pass


def driver_error(state='42000', code=230, driver='ODBC Driver 17 for SQL Server'):
    return DriverError(state, f'[{state}] [Microsoft][{driver}][SQL Server]{SECRET} ({code}) (SQLExecDirectW)')


def fake_driver():
    module = ModuleType('pyodbc')
    module.Error = DriverError
    module.connect = Mock(side_effect=AssertionError('Unscripted DB forbidden'))
    return module


class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.driver = fake_driver()
        p = patch.dict(sys.modules, {'pyodbc': self.driver})
        p.start(); self.addCleanup(p.stop)

    def capture(self, action):
        records = []
        def collect(rid, name, **fields):
            records.append({'event': name, 'request_id': rid, **fields})
        with patch.object(trace, 'event', side_effect=collect):
            action()
        for record in records:
            self.assertEqual(set(record), FIELDS)
            self.assertNotIn(SECRET, json.dumps(record))
        return records

    def client(self, failure=None, error=None, readonly=False):
        error = error or driver_error()
        cursor = Mock(description=[('total_count',)])
        cursor.fetchmany.side_effect = [[(7,)], []]
        if failure == 'execute': cursor.execute.side_effect = error
        if failure == 'fetch': cursor.fetchmany.side_effect = error
        class Connection:
            def __setattr__(self, name, value):
                if name == 'timeout' and failure == 'timeout': raise error
                object.__setattr__(self, name, value)
        conn = Connection()
        conn.cursor = Mock(side_effect=error) if failure == 'cursor' else Mock(return_value=cursor)
        conn.close = Mock()
        cls = SqlAgentReadOnlyClient if readonly else SqlClient
        client = cls.__new__(cls)
        client._settings = SimpleNamespace(sql_max_rows=20, sql_agent_max_rows=20,
            sql_agent_timeout=15, sql_connect_timeout=10, sql_agent_readonly_dsn=SECRET)
        if readonly: self.driver.connect.return_value = conn; self.driver.connect.side_effect = None
        else: client._connect = Mock(return_value=conn)
        return client, conn, cursor

    def assert_client_failure(self, client):
        with self.assertRaisesRegex(RuntimeError, '^Read-only SQL execution failed\\.$') as caught:
            client.exec_readonly('SELECT COUNT_BIG(IncidentId) FROM dbo.Incident', params=[SECRET], timeout=15)
        self.assertIs(type(caught.exception), RuntimeError)
        self.assertTrue(caught.exception.__suppress_context__)
        self.assertNotIn(SECRET, str(caught.exception))

    def test_known_driver_diagnostics(self):
        for driver in ('ODBC Driver 17 for SQL Server', 'ODBC Driver 18 for SQL Server'):
            for state, code in (('42000', 230), ('HYT00', 0), ('08001', -1)):
                with self.subTest(driver=driver, state=state):
                    records = self.capture(lambda: trace.sql_failure('query_execute', driver_error(state, code, driver)))
                    self.assertEqual((records[0]['sqlstate'], records[0]['native_code']), (state, code))

    def test_absent_invalid_and_ambiguous_diagnostics(self):
        errors = [RuntimeError('42000 '+SECRET+' (230) (SQLExecDirectW)'),
            DriverError(), DriverError('42000'), DriverError('42000', 230),
            DriverError('bad-state', SECRET), DriverError('42000', SECRET+' (230)'),
            DriverError('42000', '[HYT00] [Microsoft][ODBC Driver 17 for SQL Server]'+SECRET),
            DriverError('42000', '[42000] [Other Driver]'+SECRET+' (230) (SQLExecDirectW)'),
            DriverError('42000', driver_error().args[1], SECRET)]
        for error in errors:
            with self.subTest(shape=type(error).__name__, argc=len(error.args)):
                record = self.capture(lambda: trace.sql_failure('query_execute', error))[0]
                self.assertIsNone(record['sqlstate'])
                self.assertIsNone(record['native_code'])

    def test_multiple_records_keep_shared_sqlstate_without_choosing_native(self):
        first = driver_error().args[1]
        messages = [
            first+'; '+driver_error(code=999).args[1],
            first+'; '+first,
            first+'; [42000] another '+SECRET+' (999) (SQLExecDirectW)',
            first+'; another '+SECRET+' (999) (SQLExecute)',
        ]
        for message in messages:
            with self.subTest(multiple_records=True):
                record = self.capture(lambda: trace.sql_failure('query_execute', DriverError('42000',message)))[0]
                self.assertEqual(record['sqlstate'], '42000')
                self.assertIsNone(record['native_code'])

    def test_conflicting_sqlstates_still_return_nulls(self):
        message = driver_error().args[1]+'; '+driver_error('HYT00',0).args[1]
        record = self.capture(lambda: trace.sql_failure('query_execute', DriverError('42000',message)))[0]
        self.assertIsNone(record['sqlstate'])
        self.assertIsNone(record['native_code'])

    def test_recognized_state_without_unambiguous_native(self):
        prefix = '[42000] [Microsoft][ODBC Driver 17 for SQL Server][SQL Server]'
        for tail in (SECRET, SECRET+' (230)', SECRET+' (230) (unknownFunction)',
                     SECRET+' (۲۳۰) (SQLExecDirectW)',
                     SECRET+' (99999999999999999999999) (SQLExecDirectW)'):
            record = self.capture(lambda: trace.sql_failure('query_execute', DriverError('42000', prefix+tail)))[0]
            self.assertEqual(record['sqlstate'], '42000')
            self.assertIsNone(record['native_code'])

    def test_untrusted_stage_and_error_type_are_not_logged(self):
        error = type(SECRET, (Exception,), {})(SECRET)
        record = self.capture(lambda: trace.sql_failure(SECRET, error))[0]
        self.assertEqual(record['stage'], 'unknown')
        self.assertEqual(record['error_type'], 'Exception')

    def test_client_timeout_cursor_execute_and_fetch_stages(self):
        for failure, stage in (('timeout','query_timeout_setup'), ('cursor','cursor_setup'),
                               ('execute','query_execute'), ('fetch','result_fetch')):
            with self.subTest(failure=failure):
                client, conn, cursor = self.client(failure)
                records = self.capture(lambda: self.assert_client_failure(client))
                self.assertEqual([r['stage'] for r in records], [stage])
                self.assertEqual(records[0]['native_code'], 230)
                conn.close.assert_called_once()
                if failure == 'timeout':
                    conn.cursor.assert_not_called(); cursor.execute.assert_not_called()
                elif failure != 'cursor': cursor.close.assert_called_once()

    def test_real_connection_and_permission_boundaries(self):
        for failure, expected in (('connect','connection_open'), ('permission','permission_verification')):
            with self.subTest(failure=failure):
                client, conn, cursor = self.client(readonly=True)
                if failure == 'connect': self.driver.connect.side_effect = driver_error('08001', 53)
                with patch.object(client_module, 'verify_execution_connection',
                                  side_effect=driver_error() if failure=='permission' else None) as verify:
                    records = self.capture(lambda: self.assert_client_failure(client))
                self.assertEqual([r['stage'] for r in records], [expected, 'connection_boundary'])
                self.assertIsNotNone(records[0]['sqlstate'])
                self.assertIsNone(records[1]['sqlstate'])
                cursor.execute.assert_not_called()
                if failure == 'connect': verify.assert_not_called(); conn.close.assert_not_called()
                else: verify.assert_called_once(); conn.close.assert_called_once()

    def test_real_permission_check_failure_is_identified(self):
        client, conn, cursor = self.client(readonly=True)
        cursor.execute.side_effect = driver_error()
        records = self.capture(lambda: self.assert_client_failure(client))
        self.assertEqual(records[0]['stage'], 'permission_verification')
        self.assertEqual(records[0]['native_code'], 230)
        self.assertEqual(cursor.execute.call_count, 1)  # verification, never the application SQL
        cursor.close.assert_called_once(); conn.close.assert_called_once()

    def test_direct_connection_exception_type_and_cleanup_unchanged(self):
        client, conn, cursor = self.client(readonly=True)
        with patch.object(client_module, 'verify_execution_connection', side_effect=driver_error()):
            with self.assertRaisesRegex(PermissionError, '^Approved read-only SQL connection could not be verified\\.$') as caught:
                client._connect()
        self.assertIs(type(caught.exception), PermissionError)
        self.assertTrue(caught.exception.__suppress_context__)
        conn.close.assert_called_once()

    def test_cleanup_failure_does_not_replace_primary_error(self):
        client, conn, cursor = self.client('execute')
        cursor.close.side_effect = RuntimeError(SECRET)
        conn.close.side_effect = RuntimeError(SECRET)
        records = self.capture(lambda: self.assert_client_failure(client))
        self.assertEqual(records[0]['stage'], 'query_execute')
        self.assertEqual(records[0]['native_code'], 230)
        cursor.close.assert_called_once(); conn.close.assert_called_once()

    def test_parser_and_logger_failures_do_not_change_execution(self):
        for target in ('_odbc_codes', 'event'):
            with self.subTest(target=target):
                client, conn, cursor = self.client('execute')
                with patch.object(trace, target, side_effect=RuntimeError(SECRET)):
                    self.assert_client_failure(client)
                conn.close.assert_called_once(); cursor.close.assert_called_once()
        client, _, _ = self.client('execute')
        with patch.object(trace.logger, 'info', side_effect=RuntimeError(SECRET)):
            self.assert_client_failure(client)

    def test_no_previous_request_id_and_nested_context_reset(self):
        def action():
            with trace.measured_request(RID_A):
                trace.sql_failure('query_execute', driver_error())
                with trace.measured_request(RID_B): trace.sql_failure('query_execute', driver_error())
                trace.sql_failure('query_execute', driver_error())
            trace.sql_failure('query_execute', driver_error())
        records = self.capture(action)
        self.assertEqual([r['request_id'] for r in records], [RID_A, RID_B, RID_A, None])
        with trace.measured_request('opaque_valid-id_123'):
            self.assertEqual(self.capture(lambda: trace.sql_failure('query_execute', driver_error()))[0]['request_id'],
                             'opaque_valid-id_123')
        with trace.measured_request('invalid\nrequest'):
            self.assertIsNone(self.capture(lambda: trace.sql_failure('query_execute', driver_error()))[0]['request_id'])

    def test_concurrent_requests_and_diagnostics_do_not_increment_attempts(self):
        barrier = Barrier(2)
        def worker(rid):
            with trace.measured_request(rid) as counts:
                trace.event(rid, 'sql_execution_started')
                barrier.wait(timeout=5)
                client, conn, cursor = self.client('execute')
                self.assert_client_failure(client)
                return dict(counts)
        with patch.object(trace.logger, 'info') as log, ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, (RID_A, RID_B)))
        records = [json.loads(call.args[1]) for call in log.call_args_list]
        failures = [r for r in records if r['event']=='sql_executor_diagnostic']
        self.assertCountEqual([r['request_id'] for r in failures], [RID_A, RID_B])
        self.assertTrue(all(r['data_reads']==1 and r['llm_calls']==0 for r in results))
        def boundary():
            with trace.measured_request(RID_A) as counts:
                trace.event(RID_A, 'sql_execution_started')
                client, _, _ = self.client(readonly=True)
                self.driver.connect.side_effect = driver_error()
                self.assert_client_failure(client)
                self.assertEqual(counts['data_reads'], 1)
        with patch.object(trace.logger, 'info'): boundary()

    def test_real_log_record_filters_formatters_and_sinks_are_secret_free(self):
        from app.core.logging_setup import _STD_FORMAT
        output, stderr, stdout = io.StringIO(), io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'diagnostics.log'
            sinks = [logging.StreamHandler(output), RotatingFileHandler(path, encoding='utf-8')]
            records = []
            class Inspect(logging.Filter):
                def filter(self, record):
                    records.append(record)
                    return True
            saved = trace.logger.handlers[:], trace.logger.propagate, trace.logger.level, trace.logger.filters[:]
            try:
                trace.logger.handlers = sinks; trace.logger.propagate = False
                trace.logger.setLevel(logging.INFO); trace.logger.filters = [Inspect()]
                for sink in sinks: sink.setFormatter(logging.Formatter(_STD_FORMAT))
                with redirect_stderr(stderr), redirect_stdout(stdout):
                    with trace.measured_request(RID_A):
                        client, _, _ = self.client('execute'); self.assert_client_failure(client)
                    with patch.object(trace, '_odbc_codes', side_effect=RuntimeError(SECRET)):
                        trace.sql_failure('query_execute', driver_error())
                for record in records:
                    self.assertIsNone(record.exc_info); self.assertIsNone(record.stack_info)
                    payload=json.loads(record.getMessage().split('[CRM_TRACE] ',1)[1])
                    self.assertEqual(set(payload), FIELDS)
                for sink in sinks: sink.flush()
                for text in (output.getvalue(), stderr.getvalue(), stdout.getvalue(), path.read_text(encoding='utf-8')):
                    self.assertNotIn(SECRET, text)
            finally:
                trace.logger.handlers, trace.logger.propagate, level, trace.logger.filters = saved
                trace.logger.setLevel(level)
                for sink in sinks: sink.close()

    def test_executor_error_and_repair_input_remain_generic(self):
        from app.sql_agent.agent import SqlAgent
        from app.sql_agent.catalog import get_active_sources
        from app.sql_agent.log import SqlAgentRunLog
        from app.sql_agent import agent as agent_module, prompts
        client, _, _ = self.client('execute')
        result = SqlExecutor(client._settings, client).execute('SELECT COUNT(*) FROM dbo.Incident')
        self.assertFalse(result.ok)
        self.assertEqual(result.error, 'Read-only SQL execution failed.')
        provider = Mock()
        provider.generate.return_value = SimpleNamespace(content='{"intent":"DATA","sql":[]}', usage=None)
        agent = SqlAgent.__new__(SqlAgent)
        agent._settings = SimpleNamespace(sql_agent_repair_max_tokens=400)
        sql = 'SELECT COUNT(*) FROM dbo.Incident'
        with patch.object(agent_module, 'provider_call', return_value=nullcontext()):
            agent._call_repair(provider, sql, result.error, SqlAgentRunLog('synthetic', 'isolated'), snapshot=get_active_sources())
        self.assertEqual(provider.generate.call_args.args[0], prompts.build_repair_prompt(sql, result.error))
        self.assertNotIn(SECRET, str(provider.generate.call_args))

    def test_normal_sse_actual_client_errors_and_real_zero(self):
        # Real ASGI endpoints, router, validator, executor AND exec_readonly.
        # Only auth identity and driver I/O/verification are synthetic fixtures.
        from test_incident_count_chat_acceptance import CountChatAcceptance
        for stream in (False, True):
            for kind, count in (('success', 7), ('success', 0), ('success', 2147483648),
                                ('permission', None), ('timeout', None), ('empty', None), ('null', None)):
                with self.subTest(stream=stream, kind=kind, count=count):
                    fixture = CountChatAcceptance('test_correct_count_normal_and_sse')
                    fixture.setUp()
                    try:
                        failure = 'execute' if kind in ('permission','timeout') else None
                        error = driver_error('HYT00',0) if kind=='timeout' else driver_error()
                        client, conn, cursor = self.client(failure, error, readonly=True)
                        cursor.fetchmany.side_effect = ([[]] if kind=='empty' else [[(count,)], []])
                        fixture.executor._client = client
                        with patch.object(client_module, 'verify_execution_connection', return_value=None), \
                                patch.object(trace.logger, 'info') as log:
                            result, text, terminal = fixture.ask(stream)
                        success = kind=='success'
                        self.assertEqual(result['meta']['status'], 'done' if success else 'execution_failed')
                        self.assertIs(result['meta']['query_executed'], success)
                        self.assertEqual(result['meta']['llm_calls'], 0)
                        fixture.provider.assert_not_called(); fixture.agent.answer.assert_not_called()
                        self.assertEqual(result['meta']['route'], 'INCIDENT_COUNT_SQL')
                        self.assertEqual(result['meta']['data_reads'], 1)
                        self.assertEqual(cursor.execute.call_count, 1)
                        self.assertIn('COUNT_BIG([IncidentId]) AS [total_count]', cursor.execute.call_args.args[0])
                        self.assertNotIn(SECRET, json.dumps(result, default=str))
                        if success:
                            self.assertIn('تعداد تیکت: '+str(count), text)
                            self.assertEqual(result['table']['rows'], [{'total_count':count}])
                        else:
                            self.assertNotIn('تعداد تیکت: 0', text)
                            self.assertEqual(fixture.service._sessions.get(result['session_id']), [])
                        if terminal:
                            self.assertEqual(terminal['status'], 'done' if success else 'execution_failed')
                        diagnostics = [json.loads(call.args[1]) for call in log.call_args_list
                            if call.args and call.args[0]=='[CRM_TRACE] %s']
                        diagnostics = [r for r in diagnostics if r['event']=='sql_executor_diagnostic']
                        if failure:
                            self.assertEqual(len(diagnostics), 1)
                            self.assertEqual(set(diagnostics[0]), FIELDS)
                            self.assertEqual(diagnostics[0]['request_id'], result['meta']['request_id'])
                            self.assertEqual(diagnostics[0]['stage'], 'query_execute')
                        else: self.assertEqual(diagnostics, [])
                        conn.close.assert_called_once(); cursor.close.assert_called_once()
                    finally:
                        fixture.doCleanups()

    def test_filter_failure_is_silent_and_does_not_replace_error(self):
        class BrokenFilter(logging.Filter):
            def filter(self, record): raise RuntimeError(SECRET)
        original = trace.logger.filters[:], trace.logger.level
        output = io.StringIO()
        try:
            trace.logger.filters = [BrokenFilter()]; trace.logger.setLevel(logging.INFO)
            with redirect_stderr(output), redirect_stdout(output):
                client, conn, cursor = self.client('execute'); self.assert_client_failure(client)
            self.assertNotIn(SECRET, output.getvalue())
            conn.close.assert_called_once(); cursor.close.assert_called_once()
        finally:
            trace.logger.filters, level = original
            trace.logger.setLevel(level)

    def test_import_has_no_cycle_or_eager_agent_dependency(self):
        # A fresh interpreter exercises real config imports, but blocks I/O first.
        code = '''import sys,builtins,io,socket
sys.path[:0]=['backend','backend/.venv/Lib/site-packages']
real_open=builtins.open
def guarded(file,*a,**k):
    if any(p.startswith('.env') for p in str(file).replace('\\\\','/').lower().split('/')): raise AssertionError('env forbidden')
    return real_open(file,*a,**k)
builtins.open=io.open=guarded
def deny(*a,**k): raise AssertionError('network forbidden')
socket.socket.connect=socket.socket.connect_ex=socket.create_connection=deny
from app.sql.client import SqlClient
from app.sql_agent import trace
assert 'app.sql_agent.agent' not in sys.modules
assert 'app.services.chat_service' not in sys.modules
assert 'pyodbc' not in sys.modules
assert not trace._measurement.get()
print('IMPORT_OK')
'''
        result = subprocess.run([sys.executable,'-I','-S','-B','-c',code],capture_output=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))
        self.assertIn(b'IMPORT_OK',result.stdout)
        tree=ast.parse((Path(__file__).parent/'app/sql_agent/trace.py').read_text(encoding='utf-8'))
        for node in tree.body:
            if isinstance(node,ast.ImportFrom): self.assertFalse((node.module or '').startswith('app.'))


if __name__ == '__main__':
    unittest.main(verbosity=2)

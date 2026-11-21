"""Only the actual bounded client method, with connection I/O mocked."""
import sys
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace, ModuleType

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / '.venv/Lib/site-packages')]
from app.sql.client import SqlClient, ReadOnlyViolationError


class TimeoutContract(unittest.TestCase):
    def client(self, failure=None):
        cursor = Mock(description=[('value',)])
        cursor.fetchmany.side_effect = [[(0,)], []]
        class Connection:
            closed = False
            def __setattr__(self, key, value):
                if key == 'timeout' and failure == 'timeout':
                    raise RuntimeError('SECRET driver detail')
                object.__setattr__(self, key, value)
            def close(self):
                self.closed = True
                if failure == 'cleanup':
                    raise RuntimeError('SECRET cleanup')
        conn = Connection()
        conn.cursor = Mock(return_value=cursor)
        client = SqlClient.__new__(SqlClient)
        client._settings = SimpleNamespace(sql_max_rows=200)
        client._connect = Mock(return_value=conn)
        return client, conn, cursor

    def test_success(self):
        client, conn, cursor = self.client()
        result = client.exec_readonly('SELECT 0 AS value', max_rows=2, timeout=15)
        self.assertEqual(result['rows'], [{'value': 0}])
        self.assertEqual(conn.timeout, 15)
        self.assertTrue(conn.closed)
        cursor.close.assert_called_once()

    def test_failures_and_cleanup(self):
        for stage in ['connect', 'timeout', 'execute', 'fetch', 'cleanup']:
            with self.subTest(stage=stage):
                client, conn, cursor = self.client(stage)
                if stage == 'connect':
                    client._connect.side_effect = RuntimeError('SECRET connect')
                if stage in ['execute', 'cleanup']:
                    cursor.execute.side_effect = RuntimeError('SECRET execute')
                if stage == 'fetch':
                    cursor.fetchmany.side_effect = RuntimeError('SECRET fetch')
                cursor.close.side_effect = RuntimeError('SECRET cleanup')
                with self.assertRaisesRegex(RuntimeError, '^Read-only SQL execution failed.$') as exc:
                    client.exec_readonly('SELECT 1', timeout=15)
                self.assertTrue(exc.exception.__suppress_context__)
                if stage in ['connect', 'timeout']:
                    cursor.execute.assert_not_called()
                    conn.cursor.assert_not_called()
                if stage != 'connect':
                    self.assertTrue(conn.closed)

    def test_invalid_configuration_before_connect(self):
        for value in [None, True, 0, -1, '15', 1.5]:
            client, _, _ = self.client()
            with self.subTest(value=value), self.assertRaises(ValueError):
                client.exec_readonly('SELECT 1', timeout=value)
            client._connect.assert_not_called()
        for value in [True, 0, -1, '2', 1.5]:
            client, _, _ = self.client()
            with self.subTest(max_rows=value), self.assertRaises(ValueError):
                client.exec_readonly('SELECT 1', max_rows=value, timeout=15)
            client._connect.assert_not_called()
        client, _, _ = self.client()
        with self.assertRaises(ReadOnlyViolationError):
            client.exec_readonly('SELECT 1 -- comment', timeout=15)
        client._connect.assert_not_called()

    def test_connect_timeout_is_distinct(self):
        client, conn, cursor = self.client()
        client._settings = SimpleNamespace(sql_connect_timeout=7, sql_host='synthetic',
            sql_port=1, sql_database='synthetic', sql_auth_mode='windows', sql_max_rows=2)
        client._build_conn_kwargs = lambda: {'driver': 'synthetic'}
        module = ModuleType('pyodbc')
        module.Error = RuntimeError
        module.connect = Mock(return_value=conn)
        client._connect = lambda: SqlClient._connect(client)
        with patch.dict(sys.modules, {'pyodbc': module}):
            client.exec_readonly('SELECT 1', timeout=3)
        self.assertEqual(module.connect.call_args.kwargs['timeout'], 7)
        self.assertEqual(conn.timeout, 3)
        for value in [None, True, 0, -1, '7']:
            client._settings.sql_connect_timeout = value
            with self.assertRaises(ValueError):
                SqlClient._connect(client)

    def test_empty_and_bounded_fetch(self):
        client, conn, cursor = self.client()
        cursor.fetchmany.side_effect = [[]]
        self.assertEqual(client.exec_readonly('SELECT 0 AS value', timeout=15)['rows'], [])
        cursor.close.assert_called_once()
        self.assertTrue(conn.closed)
        client, conn, cursor = self.client()
        cursor.fetchmany.side_effect = [[(1,), (2,), (3,)]]
        result = client.exec_readonly('SELECT 1 AS value', max_rows=2, timeout=15)
        self.assertEqual(result['rows'], [{'value': 1}, {'value': 2}])
        self.assertIs(result['truncated'], True)
        cursor.close.assert_called_once()
        self.assertTrue(conn.closed)


if __name__ == '__main__':
    unittest.main()

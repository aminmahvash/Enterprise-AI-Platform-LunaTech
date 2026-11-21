"""Offline recorder regressions: synthetic cursor only, no app or live I/O."""
import sys
from pathlib import Path
import socket
from types import ModuleType
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

def forbidden(*args, **kwargs):
    raise AssertionError('Network/DB access is forbidden in recorder tests.')

socket.create_connection = socket.socket.connect = socket.socket.connect_ex = forbidden
socket.getaddrinfo = forbidden
driver = ModuleType('pyodbc')
driver.connect = forbidden
sys.modules['pyodbc'] = driver

from scripts.sql_fetch_recorder import RecordingCursor, RecordingError, assert_count_matches

SQL = 'SELECT COUNT_BIG([IncidentId]) AS [total_count] FROM [dbo].[Incident]'


class RecorderContract(unittest.TestCase):
    def cursor(self, batches):
        raw = Mock()
        raw.fetchmany.side_effect = batches
        return RecordingCursor(raw, SQL), raw

    def test_one_batch_then_empty_keeps_data_and_batch_order(self):
        cursor, raw = self.cursor([[(7,)], []])
        cursor.execute(SQL, ())
        self.assertEqual(cursor.fetchmany(200), [(7,)])
        self.assertEqual(cursor.fetchmany(200), [])
        self.assertEqual(cursor.recorder.batches, (((7,),), ()))
        self.assertEqual(cursor.recorder.result(), ((7,),))
        self.assertEqual(assert_count_matches(cursor.recorder, [{'total_count': 7}]), 7)
        raw.execute.assert_called_once_with(SQL, ())

    def test_multiple_batches_then_empty_preserve_every_row(self):
        cursor, _ = self.cursor([[(1,), (2,)], [(3,)], []])
        cursor.execute(SQL)
        for _ in range(3): cursor.fetchmany(2)
        self.assertEqual(cursor.recorder.batches, (((1,), (2,)), ((3,),), ()))
        self.assertEqual(cursor.recorder.result(), ((1,), (2,), (3,)))
        with self.assertRaises(AssertionError):
            assert_count_matches(cursor.recorder, [{'total_count': 1}])

    def test_genuinely_empty_result_is_not_a_zero_count(self):
        cursor, _ = self.cursor([[]])
        cursor.execute(SQL)
        cursor.fetchmany(200)
        self.assertEqual(cursor.recorder.batches, ((),))
        self.assertEqual(cursor.recorder.result(), ())
        with self.assertRaises(AssertionError):
            assert_count_matches(cursor.recorder, [{'total_count': 0}])

    def test_real_zero_is_preserved_as_one_row(self):
        cursor, _ = self.cursor([[(0,)], []])
        cursor.execute(SQL)
        cursor.fetchmany(200); cursor.fetchmany(200)
        self.assertEqual(cursor.recorder.result(), ((0,),))
        self.assertEqual(assert_count_matches(cursor.recorder, [{'total_count': 0}]), 0)

    def test_execute_error_propagates_and_cannot_become_empty_success(self):
        cursor, raw = self.cursor([])
        error = PermissionError('PRIVATE_SYNTHETIC_ERROR')
        raw.execute.side_effect = error
        with self.assertRaises(PermissionError) as caught: cursor.execute(SQL)
        self.assertIs(caught.exception, error)
        raw.fetchmany.assert_not_called()
        self.assertEqual(cursor.recorder.failure, ('query_execute', 'PermissionError'))
        self.assertNotIn('PRIVATE_SYNTHETIC_ERROR', repr(vars(cursor.recorder)))
        with self.assertRaises(RecordingError): cursor.recorder.result()
        with self.assertRaises(RecordingError): assert_count_matches(cursor.recorder, [])

    def test_fetch_failure_keeps_batches_but_forbids_success(self):
        cursor, _ = self.cursor([[(7,)], TimeoutError('PRIVATE_SYNTHETIC_TIMEOUT')])
        cursor.execute(SQL); cursor.fetchmany(200)
        with self.assertRaises(TimeoutError): cursor.fetchmany(200)
        self.assertEqual(cursor.recorder.batches, (((7,),),))
        self.assertEqual(cursor.recorder.failure, ('result_fetch', 'TimeoutError'))
        with self.assertRaises(RecordingError): cursor.recorder.result()

    def test_unfinished_fetch_cannot_be_reported_as_complete(self):
        cursor, _ = self.cursor([[(7,)]])
        cursor.execute(SQL); cursor.fetchmany(200)
        with self.assertRaises(RecordingError): cursor.recorder.result()

    def test_response_mismatch_and_missing_evidence_fail(self):
        cursor, _ = self.cursor([[(7,)], []])
        cursor.execute(SQL); cursor.fetchmany(200); cursor.fetchmany(200)
        for response in ([], [{'total_count': 0}], [{'total_count': 13}]):
            with self.subTest(response=response), self.assertRaises(AssertionError):
                assert_count_matches(cursor.recorder, response)
        missing, _ = self.cursor([])
        with self.assertRaises(RecordingError):
            assert_count_matches(missing.recorder, [{'total_count': 7}])

    def test_invalid_fetched_counts_are_not_coerced(self):
        for value in (None, True, -1, 1.5, '7'):
            with self.subTest(value=value):
                cursor, _ = self.cursor([[(value,)], []])
                cursor.execute(SQL); cursor.fetchmany(200); cursor.fetchmany(200)
                with self.assertRaises(AssertionError):
                    assert_count_matches(cursor.recorder, [{'total_count': value}])

    def test_response_boolean_is_not_the_integer_count(self):
        cursor, _ = self.cursor([[(1,)], []])
        cursor.execute(SQL); cursor.fetchmany(200); cursor.fetchmany(200)
        with self.assertRaises(AssertionError):
            assert_count_matches(cursor.recorder, [{'total_count': True}])

    def test_preliminary_queries_are_not_recorded_or_rewritten(self):
        cursor, raw = self.cursor([[(99,)], [(7,)], []])
        cursor.execute('SELECT SYNTHETIC_PREFLIGHT', ('synthetic',))
        cursor.fetchmany(200)
        self.assertEqual(cursor.recorder.batches, ())
        cursor.execute(SQL); cursor.fetchmany(200); cursor.fetchmany(200)
        self.assertEqual(cursor.recorder.result(), ((7,),))
        self.assertEqual(raw.execute.call_args_list[0].args,
                         ('SELECT SYNTHETIC_PREFLIGHT', ('synthetic',)))
        cursor.close(); raw.close.assert_called_once()

    def test_request_recordings_do_not_share_batches(self):
        first, _ = self.cursor([[(7,)], []])
        second, _ = self.cursor([[(13,)], []])
        for cursor in (first, second): cursor.execute(SQL)
        first.fetchmany(200); second.fetchmany(200)
        second.fetchmany(200); first.fetchmany(200)
        self.assertEqual(first.recorder.result(), ((7,),))
        self.assertEqual(second.recorder.result(), ((13,),))


if __name__ == '__main__': unittest.main(verbosity=2)

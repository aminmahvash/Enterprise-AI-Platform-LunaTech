"""Launcher diagnostics only: no SQL, network, owner files or real consent."""
import io,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import run_owner_pilot as launcher
from app.sql_agent import owner_runtime,owner_enrollment


class Output(io.StringIO):
    def reconfigure(self,**kwargs):pass


class Diagnostics(unittest.TestCase):
    def test_known_permission_and_eof_errors_are_distinct_without_raw_details(self):
        for error,code in ((PermissionError('EXPLICIT_OWNER_CONFIRMATION_REQUIRED'),'EXPLICIT_OWNER_CONFIRMATION_REQUIRED'),
            (PermissionError('WRONG_LAUNCHER_OWNER'),'WRONG_LAUNCHER_OWNER'),
            (PermissionError('PRIVATE_CONFIG_ACL_FAILED'),'PRIVATE_CONFIG_ACL_FAILED'),
            (EOFError(),'OWNER_INPUT_CLOSED'),
            (PermissionError('Approved read-only SQL connection could not be verified.'),'READONLY_SQL_PREFLIGHT_FAILED'),
            (RuntimeError('PASSWORD_SENTINEL'),'LOCAL_STARTUP_FAILED'),
            (ValueError('SECRET_TOKEN_SENTINEL'),'LOCAL_STARTUP_FAILED')):
            self.assertEqual(launcher.startup_error_code(error),code)

    def test_empty_wrong_and_closed_input_have_no_enrollment_or_sql_effects(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);review=root/'review.json';document={'scope_hash':'SYNTHETIC_SCOPE'}
            review.write_text(json.dumps({'review':document,'review_hash':owner_enrollment.digest(document)}))
            before={p.name:p.read_bytes() for p in root.iterdir()}
            for answer,code in (('', 'EXPLICIT_OWNER_CONFIRMATION_REQUIRED'),
                                ('SYNTHETIC_WRONG','EXPLICIT_OWNER_CONFIRMATION_REQUIRED'),
                                (EOFError(),'OWNER_INPUT_CLOSED')):
                output=Output();input_mock=Mock(side_effect=answer) if isinstance(answer,Exception) else Mock(return_value=answer)
                with patch.object(sys,'argv',['run_owner_pilot','--enroll-review',str(review)]),\
                     patch.object(sys,'stdout',output),patch.object(sys.stdin,'isatty',return_value=True),\
                     patch('builtins.input',input_mock),patch('pyodbc.connect') as sql,\
                     patch.object(owner_enrollment,'review_document',side_effect=AssertionError('NO_OWNER_FILE_READ')) as local_review,\
                     patch.object(launcher,'loopback_listener',side_effect=AssertionError('NO_SERVER')) as listen,\
                     patch.object(launcher.subprocess,'run',side_effect=AssertionError('NO_PROCESS')) as process:
                    with self.assertRaises(SystemExit) as stopped:launcher.cli()
                    self.assertEqual(stopped.exception.code,1)
                    self.assertIn('کد: '+code,output.getvalue())
                    sql.assert_not_called();local_review.assert_not_called();listen.assert_not_called();process.assert_not_called()
                self.assertEqual(before,{p.name:p.read_bytes() for p in root.iterdir()})

    def test_valid_personal_input_is_forwarded_unchanged_and_not_auto_generated(self):
        with tempfile.TemporaryDirectory() as folder:
            review=Path(folder)/'review.json';hash=owner_enrollment.digest({'scope_hash':'SYNTHETIC'})
            review.write_text(json.dumps({'review_hash':hash}));typed=owner_enrollment.confirmation_for(hash)
            with patch.object(sys,'argv',['run_owner_pilot','--enroll-review',str(review)]),\
                 patch.object(sys,'stdout',Output()),patch.object(sys.stdin,'isatty',return_value=True),\
                 patch('builtins.input',return_value=typed) as prompt,\
                 patch.object(owner_runtime,'setup_config',side_effect=PermissionError('SYNTHETIC_STOP')) as setup:
                with self.assertRaisesRegex(PermissionError,'SYNTHETIC_STOP'):launcher.main()
                self.assertEqual(setup.call_args.kwargs['confirmation'],typed)
                self.assertNotIn('consent_source',setup.call_args.kwargs)
                prompt.assert_called_once_with('تأیید مالک> ')

    def test_noninteractive_input_is_still_rejected_before_prompt_or_setup(self):
        with patch.object(sys,'argv',['run_owner_pilot','--enroll-review','SYNTHETIC_NOT_READ']),\
             patch.object(sys,'stdout',Output()),patch.object(sys.stdin,'isatty',return_value=False),\
             patch('builtins.input') as prompt,patch.object(owner_runtime,'setup_config') as setup:
            with self.assertRaisesRegex(PermissionError,'INTERACTIVE_OWNER_ACTION_REQUIRED'):launcher.main()
            prompt.assert_not_called();setup.assert_not_called()


if __name__=='__main__':unittest.main()

"""One-command lifecycle: no prompt, duplicate server, foreign PID kill or rebuild."""
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from app.sql_agent import owner_local_control as control,owner_runtime,owner_enrollment

def args(**values):
    return SimpleNamespace(**dict(dict(port=18001,configure_owner=False,revoke_owner=False,status=False,stop=False,
        serve=False,launch_id='',no_browser=True,batch_sql_limit=None,batch_provider_limit=None),**values))

class Launcher(unittest.TestCase):
    def setUp(self):
        p=patch.object(owner_runtime,'config_path',return_value=Path(tempfile.gettempdir())/'owner.synthetic.json')
        p.start();self.addCleanup(p.stop)
    def test_repeated_start_uses_private_existing_runtime_without_prompt_sql_or_spawn(self):
        current=dict(running=True,ready=True,build_id='fixture',runtime_id='fixture',control_key='PRIVATE_CAPABILITY_SENTINEL')
        with patch.object(owner_enrollment,'private_acl'),patch.object(control,'control',return_value=current),\
             patch.object(control.subprocess,'Popen') as spawn,patch('builtins.input') as prompt,\
             patch.object(owner_enrollment,'configure_continuous') as configure,patch.object(control.sys,'stdout',io.StringIO()) as output:
            control.launch(args());spawn.assert_not_called();prompt.assert_not_called();configure.assert_not_called()
            self.assertNotIn('PRIVATE_CAPABILITY_SENTINEL',output.getvalue())

    def test_stop_and_status_never_kill_an_unverified_process(self):
        with patch.object(owner_enrollment,'private_acl'),patch.object(control,'control',return_value=None),\
             patch.object(control.subprocess,'Popen') as spawn,patch.object(control.sys,'stdout',io.StringIO()) as output:
            control.launch(args(status=True));control.launch(args(stop=True))
            spawn.assert_not_called();self.assertIn('no process stopped',output.getvalue())

    def test_frontend_is_built_only_when_source_or_output_requires_it(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);front=root/'frontend';(front/'src').mkdir(parents=True)
            (front/'node_modules/vite/bin').mkdir(parents=True)
            (front/'node_modules/vite/bin/vite.js').write_text('// synthetic')
            source=front/'src/test.js';source.write_text('// v1')
            def build(*a,**kw):
                (front/'dist-owner-pilot').mkdir(exist_ok=True)
                (front/'dist-owner-pilot/index.html').write_text('synthetic')
                return SimpleNamespace(returncode=0)
            with patch.object(control.shutil,'which',return_value='synthetic-node'),patch.object(control.subprocess,'run',side_effect=build) as run:
                first,built=control.frontend_build(root);self.assertTrue(built)
                second,built=control.frontend_build(root);self.assertFalse(built);self.assertEqual(first,second)
                run.assert_called_once();source.write_text('// v2')
                third,built=control.frontend_build(root);self.assertTrue(built);self.assertNotEqual(third,first)
                self.assertEqual(run.call_count,2)

    def test_private_control_rejects_unauthenticated_or_foreign_runtime(self):
        local=Mock();local.__enter__=Mock(return_value=local);local.__exit__=Mock(return_value=False)
        local.get.return_value.status_code=403
        with patch.object(control,'read_record',return_value=dict(control_key='SYNTHETIC_PRIVATE_KEY',runtime_id='expected')),patch('httpx.Client',return_value=local):
            self.assertIsNone(control.control(18001))
            local.get.return_value.status_code=200;local.get.return_value.json.return_value=dict(runtime_id='foreign',ready=True)
            self.assertIsNone(control.control(18001))

if __name__=='__main__':unittest.main()

"""Forward a selected Gemini credential only to the approved owner launcher's 18004 child."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from unittest.mock import patch

root = Path.cwd()
run = subprocess.run
mode, selection, dash, chart, *flags = sys.argv[1:]
assert len(flags) <= 2
detail, source_chips = (flags + ["false", "false"])[:2]
assert mode in {"start", "stop"} and selection in {"old", "current"}
assert all(value in {"true", "false"} for value in (dash, chart, detail, source_chips))
launcher = root.parent.parent / 'dynamics-sales-b-20261104/launch_b.py'
qbank = root.parent.parent / 'dynamics-text2sql-20261110/qbank'
os.environ.update(DASHBOARD_TAB=dash, RESULT_CHART=chart, DASHBOARD_DETAIL=detail, SOURCE_CHIPS=source_chips, DEFAULT_TIME_CREATEDON='true',
                  CLARIFY_BUTTONS='false', GEMINI_KEY_FROM_ENV='true', TEXT2SQL_ENABLED='true',
                  UNIFIED_CHAT_ENABLED='true', OFFLINE_RULES_ENABLED='false',
                  FLUENT_ANSWER_ENABLED='true', SCHEMA_BUILDER_ENABLED='true')

def launch_18004(command, **kwargs):
    if "--port" not in command or command[command.index("--port") + 1] != "18004":
        raise ValueError("Unexpected port from the owner launcher")
    if mode == "start" and selection == "old":
        env = kwargs["env"]
        key = env.pop("GEMINI_API_KEY_OLD", "")
        if len(key) < 4:
            raise ValueError("GEMINI_API_KEY_OLD is unavailable")
        env["GEMINI_API_KEY"] = key
        (qbank / "DASHBOARD-KEY-WITNESS.json").write_text(json.dumps({
            "variable": "GEMINI_API_KEY_OLD", "target": "GEMINI_API_KEY", "last_four": key[-4:],
        }), encoding="utf-8")
    if mode == "start":
        # This launcher is for the continuous owner service. The imported
        # acceptance launcher adds per-process diagnostic batch overrides.
        command = list(command)
        for option in ("--batch-sql-limit", "--batch-provider-limit"):
            if option in command:
                index = command.index(option)
                del command[index:index + 2]
    return run(command, **kwargs)

sys.argv = [str(launcher), mode]
with patch.object(subprocess, "run", launch_18004):
    runpy.run_path(str(launcher), run_name="__main__")

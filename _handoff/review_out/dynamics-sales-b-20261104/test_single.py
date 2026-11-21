import os, sys, json, time, hashlib, logging, pathlib, re
sys.stdout.reconfigure(encoding='utf-8')
from datetime import datetime, timezone

logging.disable(logging.CRITICAL)
ROOT = pathlib.Path(r'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree')
CANON = pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
OUT = pathlib.Path(r'C:\Lunatech\review_out\dynamics-sales-b-20261104')

sys.path.insert(0, str(CANON / 'backend/.venv/Lib/site-packages'))
from dotenv import dotenv_values
for k, v in dotenv_values(CANON / '.env').items():
    if v is not None: os.environ[k] = v
for k in ('DATA_DIR', 'UPLOAD_DIR', 'VECTOR_STORE_PATH'):
    if os.environ.get(k) and not pathlib.Path(os.environ[k]).is_absolute():
        os.environ[k] = str(CANON / os.environ[k])
os.environ['LUNATECH_OWNER_STATE_DIR'] = json.loads((OUT / 'isolated-state.json').read_text())['path']
os.environ['LUNATECH_ACCEPTANCE_BUDGET'] = str(OUT / 'acceptance-budget.json')
sys.path.insert(0, str(ROOT / 'backend'))

import httpx
from app.sql_agent import owner_runtime as runtime, owner_enrollment as enrollment
from app.sql_agent.owner_local_control import control
from app.sql_agent.acceptance_budget import activate_runtime, lock_file

activate_runtime(18004, ROOT)
cfg = runtime.load_config()
enrollment.check_continuous(cfg)

status = control(18004)
print("Server status:", status.get("ready"), status.get("build_id"))

http = httpx.Client(base_url='http://127.0.0.1:18004', headers={'Origin': 'http://127.0.0.1:18004'}, trust_env=False, timeout=30)
login = control(18004, 'bootstrap')
resp = http.post('/api/local-owner/bootstrap', json=login)
print("Bootstrap:", resp.status_code)

fail_txt = OUT / "semantic_fail.txt"
if fail_txt.exists(): fail_txt.unlink()

_, profile = runtime.existing_profile(cfg)

question = "جمع کل فرصت‌های علی مختاری چقدره؟"
payload = {
    "question": question,
    "provider_mode": profile['provider'],
    "model": profile['model'],
    "connection_id": profile['id'],
    "date_filter": "all"
}

with http.stream("POST", "/api/chat/stream", json=payload) as response:
    full_text = ""
    for line in response.iter_lines():
        print("RAW LINE:", line[:120])
        if line.startswith("data: "):
            chunk = line[6:]
            if chunk == "[DONE]": break
            try:
                ev = json.loads(chunk)
                if ev.get("type") == "content":
                    full_text += ev.get("delta", "")
                elif ev.get("type") == "meta":
                    print("Meta event:", ev.get("meta"))
            except Exception as e:
                print("JSON error:", e)
    print("Full response:", full_text)

if fail_txt.exists():
    print("=== SEMANTIC FAIL FOUND ===")
    print(fail_txt.read_text(encoding='utf-8'))
else:
    print("No semantic_fail.txt created.")

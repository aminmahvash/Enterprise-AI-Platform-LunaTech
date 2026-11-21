"""Reuse the A driver against the frozen isolated version; no credential file copy."""
import sys,os,runpy,logging
from pathlib import Path
ROOT=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');OUT=Path(__file__).parent;B=OUT/'acceptance-worktree'
sys.path.insert(0,str(ROOT/'backend'));logging.disable(logging.CRITICAL)
from app.core.config import get_settings
s=get_settings();dsn=s.sql_agent_readonly_dsn;data=str(Path(s.data_dir).resolve())
# Fresh interpreter loads only the B checkout. Its approved settings travel in RAM.
import subprocess
code=(OUT/'a_smoke.py').read_text(encoding='utf-8-sig').replace(str(ROOT),str(B)).replace('18001','18002').replace("'a-live.json'","'b-smoke.json'")
(OUT/'b_smoke_body.py').write_text(code,encoding='utf-8')
raise SystemExit(subprocess.run([sys.executable,'-B',str(OUT/'b_smoke_body.py')],cwd=B,env=dict(os.environ,SQL_AGENT_READONLY_DSN=dsn,DATA_DIR=data)).returncode)

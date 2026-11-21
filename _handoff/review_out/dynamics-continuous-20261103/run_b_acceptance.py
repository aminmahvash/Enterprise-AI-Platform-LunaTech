"""Reuse the A driver against the frozen isolated version; no credential file copy."""
import sys,os,runpy,logging
from pathlib import Path
ROOT=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');OUT=Path(__file__).parent;B=OUT/'acceptance-worktree'
sys.path.insert(0,str(ROOT/'backend'));logging.disable(logging.CRITICAL)
from app.core.config import get_settings
s=get_settings();dsn=s.sql_agent_readonly_dsn;data=str(Path(s.data_dir).resolve())
# Fresh interpreter loads only the B checkout. Its approved settings travel in RAM.
import subprocess
raise SystemExit(subprocess.run([sys.executable,'-B',str(OUT/'b_acceptance_body.py')],cwd=B,env=dict(os.environ,SQL_AGENT_READONLY_DSN=dsn,DATA_DIR=data)).returncode)

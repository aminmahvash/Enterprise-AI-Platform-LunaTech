"""Start isolated acceptance via the existing official launcher; credentials stay in RAM."""
import sys,os,subprocess,logging
from pathlib import Path
ROOT=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');B=Path(__file__).parent/'acceptance-worktree'
sys.path.insert(0,str(ROOT/'backend'));logging.disable(logging.CRITICAL)
from app.core.config import get_settings
s=get_settings();env=dict(os.environ,SQL_AGENT_READONLY_DSN=s.sql_agent_readonly_dsn,DATA_DIR=str(Path(s.data_dir).resolve()))
raise SystemExit(subprocess.run([sys.executable,'-B',str(B/'backend/run_owner_pilot.py'),'--port','18002','--no-browser','--batch-sql-limit','120','--batch-provider-limit','30'],cwd=B,env=env).returncode)

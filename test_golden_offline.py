"""Compatibility entry point; canonical runner is backend/test_golden_offline.py."""
from pathlib import Path
import runpy
if __name__ == '__main__':
    runpy.run_path(str(Path(__file__).resolve().parent/'backend/test_golden_offline.py'),run_name='__main__')

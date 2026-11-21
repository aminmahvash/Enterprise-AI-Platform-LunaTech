import sys
import os
import json
import logging
import traceback

sys.path.insert(0, os.path.abspath("backend"))

# Hook into logger
import app.services.chat_service as cs_module

original_warning = cs_module.logger.warning
captured_errors = []

def custom_warning(msg, *args, **kwargs):
    if "[INCIDENT_SQL] failed" in str(msg):
        # Format the exc info or inspect current exc
        exc_type, exc_val, exc_tb = sys.exc_info()
        tb_str = "".join(traceback.format_exception(exc_type, exc_val, exc_tb)) if exc_val else "No exc_info"
        captured_errors.append({
            "msg": msg % args if args else msg,
            "exc_type": str(exc_type),
            "exc_val": str(exc_val),
            "traceback": tb_str,
        })
    return original_warning(msg, *args, **kwargs)

cs_module.logger.warning = custom_warning

import test_golden_offline

def main():
    print("[DIAGNOSE] Running test_golden_offline to pinpoint UnboundLocalError...")
    try:
        test_golden_offline.run_offline_golden()
    except Exception as e:
        print(f"[DIAGNOSE] run_offline_golden raised {type(e).__name__}: {e}")

    print(f"\n[DIAGNOSE] Captured {len(captured_errors)} [INCIDENT_SQL] failure events:")
    for i, err in enumerate(captured_errors, 1):
        print(f"\n--- Event {i} ---")
        print(f"Message: {err['msg']}")
        print(f"Exception Type: {err['exc_type']}")
        print(f"Exception Value: {err['exc_val']}")
        print("Traceback:")
        print(err['traceback'])

    if captured_errors:
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())

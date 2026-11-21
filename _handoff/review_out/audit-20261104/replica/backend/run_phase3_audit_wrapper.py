"""Phase 3 Execution Wrapper (Telemetry & Structured Logging).

Records:
- UTC timestamp with timezone
- argv, cwd, python executable/version
- git HEAD, branch, status before and after
- hashes of test runner and helpers
- chat_service __file__ path as logged by child process
- complete stdout and stderr (UTF-8)
- child process exit code
- count of PASS/FAIL/ERROR/BLOCKED and offline violations
Propagates non-zero exit code on failure.
"""

import sys
import os
import re
import json
import hashlib
import platform
import subprocess
import datetime
import argparse

def get_hash(path: str) -> str:
    if not os.path.isfile(path):
        return "NOT_FOUND"
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()

def get_git_info(cwd: str) -> dict:
    info = {"head": "UNKNOWN", "branch": "UNKNOWN", "status": "UNKNOWN"}
    try:
        r_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True, check=True)
        info["head"] = r_head.stdout.strip()
    except Exception as e:
        info["head"] = f"ERROR: {e}"

    try:
        r_br = subprocess.run(["git", "branch", "--show-current"], cwd=cwd, capture_output=True, text=True, check=True)
        info["branch"] = r_br.stdout.strip() or "(detached HEAD)"
    except Exception as e:
        info["branch"] = f"ERROR: {e}"

    try:
        r_st = subprocess.run(["git", "status", "--short"], cwd=cwd, capture_output=True, text=True, check=True)
        info["status"] = r_st.stdout.strip()
    except Exception as e:
        info["status"] = f"ERROR: {e}"

    return info

def main():
    parser = argparse.ArgumentParser(description="Phase 3 Audit Execution Wrapper")
    parser.add_argument("--target-script", required=True, help="Target test script relative to target cwd")
    parser.add_argument("--target-cwd", required=True, help="Target workspace working directory")
    parser.add_argument("--output-prefix", required=True, help="Output file prefix in artifacts/phase3_turn_b/")
    parser.add_argument("--artifacts-dir", default=r"c:\Lunatech\Enterprise-AI-Platform-LunaTech\artifacts\phase3_turn_b", help="Artifacts directory")
    args = parser.parse_args()

    os.makedirs(args.artifacts_dir, exist_ok=True)

    start_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
    git_before = get_git_info(args.target_cwd)

    # Compute hashes of key files in target_cwd
    target_script_path = os.path.join(args.target_cwd, args.target_script)
    reproduce_harness = os.path.join(args.target_cwd, "backend", "test_phase3_step1_reproduce.py")
    golden_file = os.path.join(args.target_cwd, "backend", "test_golden.py")
    golden_offline_file = os.path.join(args.target_cwd, "backend", "test_golden_offline.py")

    file_hashes = {
        "target_script": {"path": target_script_path, "sha256": get_hash(target_script_path)},
        "reproduce_harness": {"path": reproduce_harness, "sha256": get_hash(reproduce_harness)},
        "test_golden": {"path": golden_file, "sha256": get_hash(golden_file)},
        "test_golden_offline": {"path": golden_offline_file, "sha256": get_hash(golden_offline_file)},
    }

    # Execute target child process
    cmd = [sys.executable, args.target_script]
    proc = subprocess.run(
        cmd,
        cwd=args.target_cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    end_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
    git_after = get_git_info(args.target_cwd)

    stdout = proc.stdout or ""
    stderr = proc.stderr or ""
    combined_output = stdout + ("\nSTDERR:\n" + stderr if stderr else "")

    # Parse results from output
    chat_service_match = re.search(r"ChatService module location:\s*(.+)", stdout)
    chat_service_file = chat_service_match.group(1).strip() if chat_service_match else "UNKNOWN"

    passes = len(re.findall(r"^\[PASS\]", stdout, re.MULTILINE))
    fails = len(re.findall(r"^\[FAIL\]", stdout, re.MULTILINE))
    errors = len(re.findall(r"^\[ERROR\]", stdout, re.MULTILINE))
    blocked = len(re.findall(r"^\[BLOCKED\]", stdout, re.MULTILINE))

    violation_match = re.search(r"(?:Offline Violations|Offline Suite Violations):\s*(\d+)", stdout)
    violations = int(violation_match.group(1)) if violation_match else 0

    telemetry = {
        "execution_id": args.output_prefix,
        "timing": {
            "start_utc": start_utc,
            "end_utc": end_utc,
        },
        "environment": {
            "os": platform.platform(),
            "python_version": sys.version,
            "python_executable": sys.executable,
            "cwd": args.target_cwd,
            "argv": sys.argv,
            "cmd": cmd,
        },
        "git_before": git_before,
        "git_after": git_after,
        "file_hashes": file_hashes,
        "process": {
            "exit_code": proc.returncode,
            "chat_service_file": chat_service_file,
        },
        "summary": {
            "passes": passes,
            "fails": fails,
            "errors": errors,
            "blocked": blocked,
            "offline_violations": violations,
            "passed_clean": (proc.returncode == 0 and violations == 0),
        }
    }

    txt_file = os.path.join(args.artifacts_dir, f"{args.output_prefix}_output.txt")
    with open(txt_file, "w", encoding="utf-8") as f:
        f.write(combined_output)

    json_file = os.path.join(args.artifacts_dir, f"{args.output_prefix}_telemetry.json")
    with open(json_file, "w", encoding="utf-8") as f:
        json.dump(telemetry, f, indent=2, ensure_ascii=False)

    print(f"Wrapper execution '{args.output_prefix}' finished. Exit code: {proc.returncode}")
    print(f"  Summary: {passes} PASS, {fails} FAIL, {errors} ERROR, {blocked} BLOCKED, {violations} violations")
    print(f"  Saved: {txt_file} & {json_file}")

    sys.exit(proc.returncode)

if __name__ == "__main__":
    main()

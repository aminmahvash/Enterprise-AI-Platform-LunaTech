"""Start an acceptance harness in the approved owner launcher's environment.

Use a separate interpreter for the harness. The launcher imports its own app
package to resolve settings, which must not shadow the worktree under test.
"""
from pathlib import Path
import runpy
import subprocess
import sys
from unittest.mock import patch


def run_harness(launcher: Path, harness: Path, *args: str):
    run = subprocess.run

    def replace_server_invocation(command, **kwargs):
        if len(command) < 3 or Path(command[2]).name != "run_owner_pilot.py":
            raise ValueError("Expected the owner launcher to invoke run_owner_pilot.py")
        if kwargs.get("cwd") is None or kwargs.get("env") is None:
            raise ValueError("Expected the owner's configured runtime directory and environment")
        return run([*command[:2], str(harness), *args], **kwargs)

    with patch.object(sys, "argv", [str(launcher), "start"]), patch.object(
        subprocess, "run", replace_server_invocation
    ):
        runpy.run_path(str(launcher), run_name="__main__")

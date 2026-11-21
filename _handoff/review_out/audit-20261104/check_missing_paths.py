import json
import os

SNAP = r"C:/Lunatech/review_out/dynamics-sales-b-20261104/baseline-snapshot.json"
WT = r"C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree"

d = json.loads(open(SNAP, encoding="utf-8").read())
cf = d["canonical_files"]
missing = [k for k in cf if not os.path.exists(os.path.join(WT, k.replace("\\", os.sep)))]
print("missing in worktree:", len(missing))
print("first 15:", missing[:15])
# which top-level areas
from collections import Counter
print(Counter(m.split(os.sep)[0] for m in missing).most_common(8))
# git says?
import subprocess
r = subprocess.run(["git", "-C", WT, "ls-files", "--error-unmatch", missing[0]], capture_output=True, text=True)
print("git ls-files for one missing:", r.stdout.strip() or r.returncode)
r2 = subprocess.run(["git", "-C", WT, "status", "--porcelain"], capture_output=True, text=True)
print("worktree dirty entries:", len(r2.stdout.strip().splitlines()))

import hashlib
import json
import os

SNAP = r"C:/Lunatech/review_out/dynamics-sales-b-20261104/baseline-snapshot.json"
ROOTS = {
    "MAIN-REPO": r"C:/Lunatech/Enterprise-AI-Platform-LunaTech",
    "DIALOGUE-WORKTREE": r"C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree",
}

d = json.loads(open(SNAP, encoding="utf-8").read())
cf = d["canonical_files"]
print("canonical entries:", len(cf), "| recorded head:", d.get("canonical_head") or d.get("head"))

for label, root in ROOTS.items():
    ok = drift = missing = 0
    drifts = []
    for rel, val in cf.items():
        path = os.path.join(root, rel.replace("/", os.sep).replace("\\", os.sep))
        if not os.path.exists(path):
            missing += 1
            continue
        expected = val.get("sha256") if isinstance(val, dict) else val
        actual = hashlib.sha256(open(path, "rb").read()).hexdigest()
        if actual == expected:
            ok += 1
        else:
            drift += 1
            if len(drifts) < 8:
                drifts.append(rel)
    print(f"{label}: match={ok} drift={drift} missing={missing} sample_drift={drifts}")

ss = d.get("shared_state")
print("shared_state entries:", len(ss) if hasattr(ss, "__len__") else ss)

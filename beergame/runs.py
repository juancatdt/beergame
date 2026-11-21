"""Saving a run. Only called when the user passes --save or --report.
Folder: runs/<date>_<confighash>_<codehash>/ ; the same config + code is never saved twice.
runs/last/ is a copy that is overwritten each time. Files: config.json, weeks.csv, summary.json."""
import csv, datetime, glob, hashlib, json, os, shutil
from dataclasses import asdict

CODE_DIR = os.path.dirname(os.path.abspath(__file__))


def code_hash():
    h = hashlib.sha256()
    for f in sorted(glob.glob(os.path.join(CODE_DIR, "*.py"))):
        h.update(open(f, "rb").read())
    return h.hexdigest()[:8]


def config_record(cfg, params):
    return {"config": asdict(cfg), "params": params}


def config_hash(record):
    return hashlib.sha256(json.dumps(record, sort_keys=True, default=str).encode()).hexdigest()[:8]


def week_rows(team, traj):
    for w in traj.weeks:
        row = {"team": team, "week": w.t + 1, "demand": w.demand, "cost": w.cost}
        for i in range(len(w.orders)):
            row[f"order_{i}"] = w.orders[i]; row[f"inventory_{i}"] = w.inventory[i]; row[f"backlog_{i}"] = w.backlog[i]
        yield row


def summary(trajs):
    return {n: {"total_cost": t.total_cost, "peak_backlog": t.peak_backlog, "bullwhip": list(t.bullwhip())} for n, t in trajs.items()}


def save(cfg, trajs, grid=None, params=None, root="runs", now=None, provenance=None, meta=None):
    """-> (folder, created). created is False when an identical run (same config + code) already exists."""
    rec = config_record(cfg, params or {})                      # provenance is NOT hashed: same values, same run
    tag = f"{config_hash(rec)}_{code_hash()}"
    existing = [d for d in glob.glob(os.path.join(root, f"*_{tag}")) if os.path.isdir(d)]
    created = not existing
    if created:
        day = (now or datetime.date.today()).isoformat()
        folder = os.path.join(root, f"{day}_{cfg_name(rec)}_{tag}")
        os.makedirs(folder)
        full = dict(rec)
        if provenance: full["provenance"] = provenance          # where each resolved value came from
        if meta: full["meta"] = meta                            # e.g. model name and sampling settings of an LLM run
        json.dump(full, open(os.path.join(folder, "config.json"), "w"), indent=2, default=str)
        logs = [{"team": n, "week": w.t + 1, "controller": c, **info}
                for n, t in trajs.items() for w in t.weeks for c, info in w.decisions.items() if "prompt" in info]
        if logs:                                                # LLM decision log: prompt, response, parsed order
            with open(os.path.join(folder, "decisions.jsonl"), "w") as f:
                for r in logs: f.write(json.dumps(r, default=str) + "\n")
        rows = [r for n, t in trajs.items() for r in week_rows(n, t)]
        with open(os.path.join(folder, "weeks.csv"), "w", newline="") as f:
            wr = csv.DictWriter(f, fieldnames=list(rows[0])); wr.writeheader(); wr.writerows(rows)
        out = {"summary": summary(trajs), "code_hash": code_hash()}
        if grid: out["sensitivity_total_cost"] = grid
        json.dump(out, open(os.path.join(folder, "summary.json"), "w"), indent=2)
    else:
        folder = existing[0]
    last = os.path.join(root, "last")
    if os.path.exists(last): shutil.rmtree(last)
    shutil.copytree(folder, last)
    return folder, created


def cfg_name(rec):
    return "mit_baseline"


def prune(root="runs", keep=10):
    """delete all but the newest `keep` saved runs (never touches runs/last). -> list of removed folders"""
    ds = sorted(d for d in glob.glob(os.path.join(root, "*")) if os.path.isdir(d) and os.path.basename(d) != "last")
    gone = ds[:-keep] if keep else ds
    for d in gone: shutil.rmtree(d)
    return gone

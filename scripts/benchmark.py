"""Reproduce deterministic reference-workflow timings; no LLM/provider calls."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import math
from pathlib import Path
import platform
import sqlite3
import statistics
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fastapi.testclient import TestClient
from app.main import create_app
from app.scenarios import SCENARIOS


def percentile(values, p):
    return sorted(values)[max(0, math.ceil(len(values)*p)-1)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=20)
    parser.add_argument("--output", type=Path, default=ROOT/"evidence/benchmark.json")
    args = parser.parse_args()
    if not 1 <= args.repetitions <= 100:
        parser.error("Use 1 to 100 repetitions per scenario")
    rows = []
    check_count = 0
    with TemporaryDirectory(prefix="reference-benchmark-") as directory:
        with TestClient(create_app(Path(directory)/"api.sqlite")) as client:
            # Warm-up once per case; no warm-up measurement is included below.
            for case in SCENARIOS:
                client.post(f"/api/scenarios/{case['id']}/run").raise_for_status()
            for repeat in range(args.repetitions):
                for case in SCENARIOS:
                    start = perf_counter()
                    response = client.post(f"/api/scenarios/{case['id']}/run")
                    elapsed = (perf_counter()-start)*1000
                    response.raise_for_status()
                    result = response.json()
                    if not result["passed"]:
                        raise RuntimeError(f"Failed deterministic checks: {case['id']}")
                    if result["live_model_calls"] != 0:
                        raise RuntimeError("Unexpected model activity")
                    check_count += len(result["checks"])
                    rows.append({"scenario":case["id"],"repeat":repeat+1,"workflow_asgi_ms":round(elapsed,4),
                                 "engine_step_ms":round(sum(s["duration_ms"] for s in result["steps"]),4),
                                 "checks":len(result["checks"]),"passed":result["passed"]})
    digest = hashlib.sha256()
    for path in sorted((ROOT/"app").glob("*.py")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    report = {
        "recorded_at":datetime.now(timezone.utc).isoformat(),
        "source_sha256":digest.hexdigest(),
        "dataset_sha256":hashlib.sha256(json.dumps(SCENARIOS,sort_keys=True).encode()).hexdigest(),
        "environment":{"python":platform.python_version(),"platform":platform.system(),"architecture":platform.machine(),
                       "sqlite":sqlite3.sqlite_version,"fastapi":version("fastapi"),"starlette":version("starlette")},
        "method":{"repetitions_per_case":args.repetitions,"case_count":len(SCENARIOS),"warmups_per_case":1,
                  "transport":"In-process ASGI TestClient; no network",
                  "workflow_asgi_ms":"Complete scenario request, including disposable fixture creation and several engine actions",
                  "engine_step_ms":"Sum of measured engine actions inside each scenario; excludes fixture creation",
                  "p95":"Nearest rank on measured workflow requests"},
        "workflow_runs":len(rows),"passed_workflow_runs":sum(row["passed"] for row in rows),
        "deterministic_checks_passed":check_count,"live_model_calls":0,"external_provider_calls":0,
        "model_provider_cost_usd":0,
        "limits":["Not production latency, throughput, availability or LLM answer accuracy.",
                  "Zero model-provider cost reflects zero model invocations; machine/infrastructure cost is not measured.",
                  "Fixed synthetic cases, single local process and warm-up; no statistical generalization claimed."],
        "scenarios":[]}
    for case in SCENARIOS:
        values = [r["workflow_asgi_ms"] for r in rows if r["scenario"]==case["id"]]
        report["scenarios"].append({"id":case["id"],"runs":len(values),"p50_ms":round(statistics.median(values),4),
                                    "p95_ms":round(percentile(values,.95),4),"max_ms":max(values)})
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2)+"\n")
    with args.output.with_suffix(".csv").open("w",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps({"workflow_runs":len(rows),"checks":check_count,"output":str(args.output),"scenarios":report["scenarios"]},indent=2))


if __name__ == "__main__":
    main()

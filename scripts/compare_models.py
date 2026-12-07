"""Run each hosted model through the upload API and score it against the five labels."""
import argparse
import json
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from invoice_desk.extract import SAMPLES, NvidiaExtractor, settings
from invoice_desk.main import create_app


def evaluate(mode, key, expected):
    engine = NvidiaExtractor(mode, key)
    results = []
    try:
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(Path(tmp) / "evaluation.db", engine)
            with TestClient(app) as client:
                for item in expected:
                    source = SAMPLES / item["file"]
                    response = client.post("/api/invoices", files={"file": (source.name, source.read_bytes())})
                    response.raise_for_status()
                    row = response.json()
                    actual = row["original_fields"]
                    matches = sum(actual[key] == target for key, target in item["fields"].items())
                    results.append({
                        "file": source.name, "case": item["case"], "actual": actual,
                        "fields_correct": matches, "status": row["status"], "reasons": row["reason_codes"],
                        "rule_match": row["status"] == item["status"] and row["reason_codes"] == item["reasons"],
                        "latency_ms": row["latency_ms"], "sql_id": row["id"],
                    })
                    print(f"{mode:6} {row['id']} {matches}/4 {row['status']:20} {row['latency_ms']} ms", flush=True)
                sql = client.get("/api/invoices").json()
                assert sql["total"] == len(expected) == sum(sql["counts"].values())
    finally:
        engine.client.close()
    return {"model": engine.model, "fields_correct": sum(row["fields_correct"] for row in results),
            "field_count": len(expected) * 4, "invoices_exact": sum(row["fields_correct"] == 4 for row in results),
            "outcomes_exact": sum(row["rule_match"] for row in results), "sql_counts": sql["counts"],
            "case_count": len(expected), "results": results}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("deliverables/model-comparison.json"))
    parser.add_argument("--mode", choices=("vision", "parse", "both"), default="both")
    args = parser.parse_args()
    env = settings()
    key = env.get("NVIDIA_API_KEY") or env.get("api_key")
    if not key:
        parser.error("Set NVIDIA_API_KEY or api_key in .env before running the live comparison.")
    expected = json.loads((SAMPLES / "expected.json").read_text(encoding="utf-8"))
    modes = ("vision", "parse") if args.mode == "both" else (args.mode,)
    with ThreadPoolExecutor(max_workers=len(modes)) as pool:
        futures = {mode: pool.submit(evaluate, mode, key, expected) for mode in modes}
        results = {mode: future.result() for mode, future in futures.items()}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"run_date": date.today().isoformat(), "models": results}, indent=2) + "\n",
                        encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()

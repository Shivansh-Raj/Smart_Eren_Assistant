"""
V3 router benchmark — measures per-layer hit rate and accuracy.

Usage:
    python v3/evaluation/benchmarks.py
    python v3/evaluation/benchmarks.py --layers L1 L2 L3
    python v3/evaluation/benchmarks.py --verbose
"""

import sys
import json
import time
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from v3.core.normalize import normalize
from v3.core.regex_router import RegexRouter
from v3.core.fuzzy_router import FuzzyRouter
from v3.core.semantic_router import SemanticRouter


def run(layers: list[str], verbose: bool):
    data_path = Path(__file__).parent / "commands.json"
    commands  = json.loads(data_path.read_text(encoding="utf-8"))

    routers = {}
    if "L1" in layers:
        routers["L1"] = RegexRouter()
    if "L2" in layers:
        f = FuzzyRouter()
        if f.available:
            routers["L2"] = f
        else:
            print("L2 (RapidFuzz) not available — install with: pip install rapidfuzz")
    if "L3" in layers:
        s = SemanticRouter()
        if s.available:
            routers["L3"] = s
        else:
            print("L3 (sentence-transformers) not available — install with: pip install sentence-transformers")

    stats: dict[str, dict] = {k: {"hits": 0, "correct": 0, "total": 0, "ms": 0.0} for k in routers}
    total = len(commands)

    for row in commands:
        cmd        = row["command"]
        expected   = row["intent"]
        hint_layer = row.get("layer", "")
        normalized = normalize(cmd)

        for layer, router in routers.items():
            t0 = time.perf_counter()
            if layer == "L1":
                result = router.route(normalized, cmd)
            else:
                result = router.route(normalized)
            elapsed = (time.perf_counter() - t0) * 1000

            stats[layer]["total"] += 1
            stats[layer]["ms"] += elapsed

            if result is None:
                if verbose:
                    print(f"  {layer} MISS  | {cmd!r:55s} | expected={expected}")
                continue

            stats[layer]["hits"] += 1
            correct = result.name == expected
            if correct:
                stats[layer]["correct"] += 1
            if verbose:
                icon = "OK" if correct else "WRONG"
                print(f"  {layer} {icon:5s} | {cmd!r:55s} | got={result.name:<20} expected={expected} conf={result.confidence:.2f}")

    print("\n" + "=" * 60)
    print(f"  Benchmark results  ({total} commands)")
    print("=" * 60)
    for layer, s in stats.items():
        hit_rate  = s["hits"] / s["total"] * 100 if s["total"] else 0
        accuracy  = s["correct"] / s["hits"] * 100 if s["hits"] else 0
        avg_ms    = s["ms"] / s["total"] if s["total"] else 0
        print(f"  {layer}  hit rate={hit_rate:5.1f}%  accuracy={accuracy:5.1f}%  avg={avg_ms:.1f}ms")
    print("=" * 60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--layers", nargs="+", default=["L1", "L2", "L3"])
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    run(args.layers, args.verbose)

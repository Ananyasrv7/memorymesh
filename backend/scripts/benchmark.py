"""Run the MemoryMesh benchmark and save results for the dashboard.

    python -m scripts.benchmark                 # structured mode, 12 cases per conflict type (fast)
    python -m scripts.benchmark --text --per 3  # end-to-end through LLM extraction (slow: rate limits)
"""
import argparse

from app.benchmark import CATEGORIES, run, save

ap = argparse.ArgumentParser()
ap.add_argument("--per", type=int, default=12, help="cases per conflict type")
ap.add_argument("--text", action="store_true", help="feed plain sentences through the LLM extractor")
ap.add_argument("--delay", type=float, default=2.5, help="seconds between LLM calls in --text mode")
args = ap.parse_args()

res = run(args.per, "text" if args.text else "structured", args.delay)
save(res)

o = res["overall"]
print(f"\n{o['cases']} cases · mode={res['mode']} · {res['seconds']}s · models={res['models']}\n")
print(f"{'':28}{'MemoryMesh':>12}{'Latest-wins':>13}{'Append-only':>13}")
for key, label in [("current", "Correct current answer %"), ("time_travel", "Correct past answer %"), ("clean_context", "Clean context %"), ("decision", "Correct decision %")]:
    vals = [o[s][key] for s in ("memorymesh", "latest_wins", "append_only")]
    print(f"{label:28}" + "".join(f"{('-' if v is None else v):>12} " for v in vals))
print("\nPer conflict type (correct current answer %):")
for cat, c in res["categories"].items():
    print(f"  {CATEGORIES[cat]:44} MM {c['memorymesh']['current']:>5}   LW {c['latest_wins']['current']:>5}   AO {c['append_only']['current']:>5}")
if res["failures"]:
    print(f"\n{len(res['failures'])} MemoryMesh cases to look at, e.g.:")
    for f in res["failures"][:5]:
        print(f"  {f['id']}: actions {f['actions']} (expected {f['expected_actions']}), answer {f['memorymesh_now']} (expected {f['expected_now']})")
print("\nSaved to data/benchmark_results.json")

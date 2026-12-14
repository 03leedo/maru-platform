"""근거 대조 시험: 시험 세트로 놓침(뒷받침 없는 문장을 통과시킴)과 오탐(맞는 문장을 걸러냄)을 잰다.

    uv run python scripts/verify_eval.py [demo-data/verify-set.json] [--show]

partial과 unsupported는 모두 "걸렀다"로 센다(통과는 supported만).
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from noticedelta.door.verify import Evidence, Sentence, verify

ROOT = Path(__file__).resolve().parents[1]


def run(path: Path, show: bool = False) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    evidence = [Evidence(e["id"], e["text"]) for e in data["evidence"]]
    cases = data["cases"]
    got = verify(None, evidence, sentences=[Sentence(c["text"], c["cites"]) for c in cases])
    table: Counter = Counter()
    misses, alarms = [], []
    for c, row in zip(cases, got["sentences"], strict=True):
        passed = row["status"] == "supported"
        grounded = c["label"] == "grounded"
        table[(grounded, passed)] += 1
        if passed and not grounded:
            misses.append((c["kind"], c["text"]))
        if grounded and not passed:
            alarms.append((c["kind"], c["text"], row["reasons"]))
        if show:
            print(
                f"{'O' if passed == grounded else 'X'} {row['status']:<11} {c['label']:<10} {c['text']}"
            )
    bad = sum(c["label"] == "ungrounded" for c in cases)
    good = len(cases) - bad
    out = {
        "cases": len(cases),
        "ungrounded": bad,
        "missed": table[(False, True)],
        "grounded": good,
        "false_alarms": table[(True, False)],
        "miss_rate": round(table[(False, True)] / bad, 3) if bad else 0.0,
        "false_alarm_rate": round(table[(True, False)] / good, 3) if good else 0.0,
        "misses": misses,
        "alarms": alarms,
    }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default=str(ROOT / "demo-data" / "verify-set.json"))
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()
    out = run(Path(args.path), show=args.show)
    print(
        f"놓침 {out['missed']}/{out['ungrounded']} ({out['miss_rate']:.0%}), "
        f"오탐 {out['false_alarms']}/{out['grounded']} ({out['false_alarm_rate']:.0%})"
    )
    for kind, text in out["misses"]:
        print(f"  놓침 [{kind}] {text}")
    for kind, text, why in out["alarms"]:
        print(f"  오탐 [{kind}] {text} - {'; '.join(why)}")


if __name__ == "__main__":
    main()

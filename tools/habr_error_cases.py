"""Повторный расчёт примеров из статьи на сохранённых предсказаниях."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
RT = ROOT / "outputs/pr63-gliner25-zero"
sys.path[:0] = [str(RT / "tools"), str(RT / "src"), str(RT), str(ROOT)]
from tune_runtime_risk import replay_actual, RiskPolicy

EXP = ROOT / "data/experiments/final-linker-v2"
CASES = {"syn-96111bbe9fb85e23", "syn-fb686cce68a9a6be", "syn-462f640ea9d8b7f7"}


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def mentions(doc):
    return [(e["message_id"], e["start"], e["end"], e["type"], e["person_id"])
            for e in doc["entities"]]


def main():
    policy = RiskPolicy.model_validate(read(EXP / "bundle/risk.json"))
    print("unknown", policy.unknown_threshold, policy.weights["phone"], policy.weights["email"])
    seen = set()
    for split, name in [("test", "session-diverse-3600-v2"), ("long", "session-workshops-192-v2"),
                        ("free", "free-dialogues-200-v1")]:
        folder = ROOT / "data/releases" / name
        assert read(folder / "manifest.json")["synthetic_only"]
        rows = read(folder / "test/targets/snapshot.json")["records"]
        predictions = read(EXP / "predictions" / (split + ".json"))
        lengths = [len(r["gold"]["messages"]) for r in rows]
        print(split, len(rows), sum(lengths), min(lengths), max(lengths))
        alerts = unknown = 0
        for row in rows:
            sid = row["session_id"]
            pred = predictions[sid]
            target = row["expected_first_alert"]
            actual = replay_actual(row, pred, policy)
            gold, found = mentions(row["gold"]), mentions(pred)
            if sid in CASES:
                seen.add(sid)
                print(sid, "target", target, "actual", actual, "gold", gold, "found", found)
            if target is None and not row["final_uncertain"] and actual is not None:
                alerts += 1
                if (gold == found and sorted(x[3] for x in gold) == ["email", "phone"]
                        and all(x[4] is None for x in gold)
                        and not any(e.get("service_contact") for e in pred["entities"])):
                    unknown += 1
        reported = read(EXP / "metrics.json")[split]["head_profile"]["full"]["alerts"]
        assert alerts == reported["fp0_numerator"]
        print("exact unassigned phone + email / false alerts", unknown, alerts)
    assert seen == CASES


if __name__ == "__main__":
    main()

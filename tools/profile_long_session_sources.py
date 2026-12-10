"""Сравнить пилот первого алерта с пакетом бенчмарка линкеров."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from statistics import median

from annotation_contract import validate
from compare_synthetic_corpora import masked_messages
from ownership import owner_ids


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verified_json(root, relative, expected_hash):
    payload = (root / relative).read_bytes()
    if hashlib.sha256(payload).hexdigest() != expected_hash:
        raise ValueError(f"Хеш входного файла не совпадает: {relative}")
    return json.loads(payload)


def profile(version, docs, outcomes):
    lengths = [len(doc["messages"]) for doc in docs]
    ids = {doc["session_id"] for doc in docs}
    if len(ids) != len(docs) or ids != set(outcomes):
        raise ValueError(f"Несогласованные ID сессий: {version}")
    classes, people, shared, unknown = Counter(), Counter(), 0, 0
    patterns = set()
    for doc in docs:
        validate(doc)
        entities = doc["entities"]
        classes.update(row["type"] for row in entities)
        people[len({p for row in entities for p in owner_ids(row["person_id"])})] += 1
        shared += any(len(owner_ids(row["person_id"])) > 1 for row in entities)
        unknown += any(not owner_ids(row["person_id"]) for row in entities)
        patterns.add(tuple(masked_messages(doc)))
    return {
        "version": version,
        "sessions": len(docs),
        "messages": sum(lengths),
        "message_count_min": min(lengths),
        "message_count_median": median(lengths),
        "message_count_max": max(lengths),
        "sessions_at_least_50_messages": sum(n >= 50 for n in lengths),
        "people_per_session": dict(sorted(people.items())),
        "sessions_with_joint_owner": shared,
        "sessions_with_unassigned_span": unknown,
        "positive_sessions": sum(outcome is not None for outcome in outcomes.values()),
        "spans_by_class": dict(sorted(classes.items())),
        "unique_value_masked_patterns": len(patterns),
    }, patterns


def compare(pilot, benchmark):
    small = read(pilot / "manifest.json")
    small_gold = read(pilot / "gold.json")
    if small_gold["sessions_sha256"] != small["sessions_sha256"]:
        raise ValueError("Эталон пилота относится к другому корпусу")
    small_docs = verified_json(pilot, "sessions.json", small["sessions_sha256"])
    small_outcomes = {row["session_id"]: row["t_gold"] for row in small_gold["sessions"]}
    small_profile, small_patterns = profile(small["version"], small_docs, small_outcomes)

    big = read(benchmark / "manifest.json")
    big_docs, big_outcomes = [], {}
    for split in ("train", "validation", "test"):
        target_name = f"{split}/targets/snapshot.json"
        input_name = f"{split}/inputs/sessions.json"
        records = verified_json(benchmark, target_name, big["files"][target_name])["records"]
        inputs = verified_json(benchmark, input_name, big["files"][input_name])
        targets = {r["session_id"]: r["gold"]["messages"] for r in records}
        if targets != {r["session_id"]: r["messages"] for r in inputs}:
            raise ValueError(f"Тексты входа и эталона расходятся: {split}")
        big_docs.extend(row["gold"] for row in records)
        big_outcomes.update((row["session_id"], row["expected_first_alert"]) for row in records)
    big_profile, big_patterns = profile("session-benchmark-2400-v5", big_docs, big_outcomes)
    return {
        "pilot": small_profile,
        "benchmark": big_profile,
        "common_exact_value_masked_patterns": len(small_patterns & big_patterns),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(compare(args.pilot, args.benchmark), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

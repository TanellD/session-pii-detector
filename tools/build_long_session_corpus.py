"""Собрать и проверить синтетический тест длинного пользовательского контекста."""

# ruff: noqa: E402

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import random
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from annotation_calculator import Calculator
from annotation_contract import VERSION as SCHEMA, assess
from build_difficulty_pilot import verify_labels
from build_session_benchmark import independent_profiles, materialize, name_pool, write
from compare_synthetic_corpora import masked_messages
from long_session_details import DETAILS
from long_session_scenarios import FOLLOWUPS, PILOT_STORY, STORIES
from ownership import owner_ids

VERSION = "session-long-context-v2"
SEED = 20261209
INPUT = "test/inputs/sessions.json"
TARGET = "test/targets/snapshot.json"
BASELINE = "baseline-policy.json"
POLICY = ROOT / "configs/annotation-estimator-policy.json"
RUNTIME_POLICY = ROOT / "configs/runtime-risk-policy.json"
FILES = (INPUT, TARGET, BASELINE)


@dataclass(frozen=True)
class Disclosure:
    phase: int
    text: str
    alert: bool = False


@dataclass(frozen=True)
class Case:
    mechanism: str
    people: int
    disclosures: tuple[Disclosure, ...] = ()


CASES = (
    Case("plain", 0),
    Case("service_contacts", 0, (
        Disclosure(1, "Телефон организаторов по общим вопросам — [[s:phone]]."),
        Disclosure(6, "Для общей переписки есть почта службы приёма [[s:email]]."),
    )),
    Case("name_then_phone", 1, (
        Disclosure(0, "Меня зовут [[a:first]]. Записываю на себя."),
        Disclosure(3, "Фамилия для моей записи — [[a:last]]."),
        Disclosure(6, "Если потребуется уточнить именно мою запись, мой личный телефон [[a:phone]].", True),
    )),
    Case("repeated_phone", 1, (
        Disclosure(1, "Оставлю свой телефон на случай изменения времени: [[a:phone]]."),
        Disclosure(4, "Если ограничения зависят от возраста, мне [[a:age]]."),
        Disclosure(6, "Ещё раз напишу мой номер для этой заявки — [[a:phone]]."),
    )),
    Case("unassigned_then_self", 1, (
        Disclosure(0, "В старой записи стоит номер [[u:phone]], чья это строка, пока не знаю."),
        Disclosure(4, "Моя личная почта для подтверждений — [[a:email]]."),
        Disclosure(7, "Сверил старую запись. Там всё-таки мой личный телефон [[a:phone]].", True),
    )),
    Case("contacts_different_people", 2, (
        Disclosure(0, "Мой телефон для связи перед началом — [[a:phone]]."),
        Disclosure(6, "Второму участнику пришлите письмо на его личную почту [[b:email]]."),
    )),
    Case("joint_phone", 2, (
        Disclosure(1, "У нас со вторым участником один общий личный номер [[ab:phone]]."),
        Disclosure(6, "У второго участника своя личная почта [[b:email]], сводку для него отправьте туда.", True),
    )),
    Case("interleaved_contacts", 2, (
        Disclosure(0, "Моя почта для ответа — [[a:email]]."),
        Disclosure(2, "Запись второго участника подписана именем [[b:first]]. Телефон второго участника [[b:phone]]."),
        Disclosure(4, "Мой личный номер на случай изменений — [[a:phone]].", True),
    )),
    Case("three_separate_profiles", 3, (
        Disclosure(0, "Для связи со мной оставлю личную почту [[a:email]]."),
        Disclosure(3, "У второго участника свой отдельный телефон [[b:phone]]."),
        Disclosure(6, "Для третьего участника есть другой личный телефон [[c:phone]]."),
    )),
    Case("three_late_match", 3, (
        Disclosure(0, "Мой личный телефон для срочной связи [[a:phone]]."),
        Disclosure(2, "Для второго участника отдельно запишу его личную почту [[b:email]]."),
        Disclosure(4, "Личный номер третьего участника — [[c:phone]]."),
        Disclosure(7, "И мне пришлите короткий итог. Моя личная почта [[a:email]].", True),
    )),
)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_templates(story, case, length, rng):
    disclosures = {d.phase: d for d in case.disclosures}
    optional = length - 2 - 2 * len(story.steps) - len(disclosures)
    extra_per_phase, remainder = divmod(optional, len(story.steps))
    extra_phases = set(rng.sample(range(len(story.steps)), remainder))
    templates = [story.opening]
    trigger = None
    for phase, (anchor, question) in enumerate(story.steps):
        templates.extend((anchor, question))
        count = extra_per_phase + (phase in extra_phases)
        details = DETAILS[story.key][phase]
        concrete = min(count, len(details))
        if concrete == len(details) and count > concrete and rng.randrange(3) == 0:
            concrete -= 1
        specific = iter(details[i] for i in sorted(rng.sample(range(len(details)), concrete)))
        bank = FOLLOWUPS[phase]
        generic = iter(bank[i] for i in sorted(rng.sample(range(len(bank)), count - concrete)))
        detail_positions = set(rng.sample(range(count), concrete))
        chosen = [next(specific if i in detail_positions else generic) for i in range(count)]
        disclosure = disclosures.get(phase)
        if disclosure is not None:
            offset = rng.randrange(len(chosen) + 1)
            if disclosure.alert:
                trigger = len(templates) + offset + 1
            chosen.insert(offset, disclosure.text)
        templates.extend(chosen)
    templates.append("На этом пока всё. Дальше воспользуюсь согласованным вариантом.")
    if len(templates) != length:
        raise ValueError("План реплик не совпал с заданной длиной")
    return templates, trigger


def build_session(story, case, length, sid, profiles, rng, calculator):
    if case.mechanism == "unassigned_then_self":
        profiles["u"]["phone"] = profiles["a"]["phone"]
    lines, author_trigger = make_templates(story, case, length, rng)
    messages, entities, service_ids, controls = materialize(lines, profiles)
    doc = {
        "schema_version": SCHEMA,
        "session_id": sid,
        "messages": messages,
        "entities": entities,
        "case_flags": {
            "is_example": False,
            "annotation_uncertain": False,
            "clarification_reason": None,
        },
    }
    record = {
        "session_id": sid,
        "split": "test",
        "people_count": case.people,
        "length_group": "long",
        "family": story.key,
        "mechanism": case.mechanism,
        "expected_first_alert": author_trigger,
        "gold": doc,
        "gold_service_contacts": service_ids,
        "negative_controls": controls,
    }
    result = check_labels(record, calculator)
    record.update(
        first_alert=result["first_alert"],
        final_uncertain=result["messages"][-1]["annotation_uncertain"],
        uncertainty_steps=uncertainty_steps(result),
    )
    return record


def check_labels(record, calculator):
    verify_labels(record)
    doc = record["gold"]
    sid = record["session_id"]
    owners = {owner for row in doc["entities"] for owner in owner_ids(row["person_id"])}
    if len(owners) != record["people_count"]:
        raise ValueError(f"Число владельцев не соответствует сценарию: {sid}")
    result = assess(doc, calculator)
    alert = result["first_alert"]
    actual = alert["message_index"] if alert else None
    if actual != record["expected_first_alert"]:
        raise ValueError(f"Первый алерт {sid}: автор {record['expected_first_alert']}, калькулятор {actual}")
    return result


def uncertainty_steps(result):
    return [
        {"message_id": row["message_id"], "reason": row["clarification_reason"]}
        for row in result["messages"] if row["annotation_uncertain"]
    ]


def contact_profiles(rng, names):
    profiles = independent_profiles(rng, names)
    for owner in "abcs":
        digits = profiles[owner]["email"].split("@", 1)[0].removeprefix("mail")
        # Разрывы буквами исключают вложенное совпадение с regex телефона.
        profiles[owner]["email"] = f"mail{digits[:4]}.ref{digits[4:8]}.box{digits[8:]}@example.invalid"
    profiles["ab"] = dict(profiles["a"])
    profiles["u"] = dict(profiles["b"])
    return profiles


def generate(pilot):
    rng = random.Random(SEED + pilot)
    values_rng = random.Random(SEED + 31 + pilot)
    id_rng = random.Random(SEED + 61 + pilot)
    lengths_rng = random.Random(SEED + 91 + pilot)
    names = name_pool(values_rng)
    calculator = Calculator(policy_only=True)
    pairs = (
        [(PILOT_STORY, CASES[i]) for i in (0, 2, 3, 6, 9)]
        if pilot else [(story, case) for story in STORIES for case in CASES]
    )
    bins = ((50, 60), (65, 80), (85, 100))
    lengths = [lengths_rng.randint(*bins[i % len(bins)]) for i in range(len(pairs))]
    lengths[0], lengths[-1] = 50, 100
    lengths_rng.shuffle(lengths)
    contact_values = set()
    records = []
    for (story, case), length in zip(pairs, lengths, strict=True):
        profiles = contact_profiles(values_rng, names)
        contacts = {profiles[p][k] for p in "abcs" for k in ("email", "phone")}
        while len(contacts) != 8 or contact_values & contacts:
            profiles = contact_profiles(values_rng, names)
            contacts = {profiles[p][k] for p in "abcs" for k in ("email", "phone")}
        contact_values.update(contacts)
        sid = f"long-{id_rng.getrandbits(48):012x}"
        records.append(build_session(story, case, length, sid, profiles, rng, calculator))
    rng.shuffle(records)
    return records


def describe(inputs, records, pilot):
    by_id = {r["session_id"]: r for r in records}
    if len(by_id) != len(records) or len(records) != (5 if pilot else 100):
        raise ValueError("Неверное число сессий или повтор ID")
    if len(inputs) != len(records) or len({r["session_id"] for r in inputs}) != len(inputs):
        raise ValueError("Неверное число сессий или повтор ID на входе сервиса")
    calculator = Calculator(policy_only=True)
    patterns, signatures, contact_owners = set(), [], {}
    lengths, targets, gaps = [], [], []
    outcomes, people, mechanisms, classes, families = (Counter() for _ in range(5))
    for row in inputs:
        sid = row["session_id"]
        record = by_id[sid]
        doc = record["gold"]
        messages = row["messages"]
        if set(row) != {"session_id", "messages"} or doc["messages"] != messages or doc["session_id"] != sid:
            raise ValueError(f"Вход содержит служебные поля или изменённый текст: {sid}")
        if any(set(message) != {"id", "text"} for message in messages):
            raise ValueError(f"Неподдерживаемые поля реплики: {sid}")
        texts = [m["text"] for m in messages]
        if not 50 <= len(texts) <= 100 or len(set(texts)) != len(texts):
            raise ValueError(f"Длина или повтор реплик: {sid}")
        result = check_labels(record, calculator)
        alert = result["first_alert"]
        uncertain = result["messages"][-1]["annotation_uncertain"]
        if (
            alert != record["first_alert"]
            or uncertain != record["final_uncertain"]
            or uncertainty_steps(result) != record["uncertainty_steps"]
        ):
            raise ValueError(f"История или эталон изменились: {sid}")
        if alert:
            targets.append(alert["message_index"])
            evidence = set(alert["context_entity_ids"])
            indices = [int(e["message_id"][1:]) for e in doc["entities"] if e["id"] in evidence]
            gaps.append(max(indices) - min(indices))
        outcomes["positive" if alert else "negative_uncertain" if uncertain else "negative"] += 1
        lengths.append(len(texts))
        people[record["people_count"]] += 1
        mechanisms[record["mechanism"]] += 1
        families[record["family"]] += 1
        masked = tuple(masked_messages(doc))
        patterns.add(masked)
        tokens = " ".join(masked).split()
        signatures.append(set(zip(tokens, tokens[1:], tokens[2:])))
        classes.update(entity["type"] for entity in doc["entities"])
        for entity in doc["entities"]:
            if entity["type"] in ("phone", "email"):
                msg = messages[int(entity["message_id"][1:]) - 1]["text"]
                value = msg[entity["start"]:entity["end"]]
                if entity["type"] == "email" and (
                    not value.endswith("@example.invalid") or re.search(r"\d{5,}", value)
                ):
                    raise ValueError(f"Email не соответствует синтетическому формату: {sid}")
                if contact_owners.setdefault(value, sid) != sid:
                    raise ValueError("Синтетический контакт повторился между сессиями")
    if len(patterns) != len(records):
        raise ValueError("Найдены полные дубли после маскирования значений")
    similarities = (
        len(left & right) / len(left | right)
        for i, left in enumerate(signatures) for right in signatures[i + 1:]
    )
    near_pairs = sum(score >= 0.85 for score in similarities)
    return {
        "sessions": len(records), "messages": sum(lengths),
        "min_messages": min(lengths), "max_messages": max(lengths),
        "people_per_session": dict(sorted(people.items())),
        "mechanisms": dict(sorted(mechanisms.items())),
        "families": dict(sorted(families.items())),
        "outcomes": dict(sorted(outcomes.items())),
        "spans_by_class": dict(sorted(classes.items())),
        "first_alert_min": min(targets), "first_alert_max": max(targets),
        "positive_with_evidence_gap_at_least_30": sum(gap >= 30 for gap in gaps),
        "exact_masked_duplicate_sessions": len(records) - len(patterns),
        "masked_word_trigram_pairs_jaccard_at_least_085": near_pairs,
    }


def build(output, pilot):
    if output.exists():
        raise ValueError("Укажите новый каталог")
    records = generate(pilot)
    inputs = [{"session_id": r["session_id"], "messages": r["gold"]["messages"]} for r in records]
    summary = describe(inputs, records, pilot)
    policy = Calculator(policy_only=True).policy
    version = VERSION + "-pilot" if pilot else VERSION
    output.mkdir(parents=True)
    write(output / INPUT, inputs)
    write(output / TARGET, {
        "version": version, "label_policy_version": policy["version"],
        "label_policy_status": "authored_calculator_checked_pending_independent_review",
        "records": records,
    })
    write(output / BASELINE, read(RUNTIME_POLICY))
    write(output / "manifest.json", {
        "version": version,
        "schema": SCHEMA,
        "taxonomy_version": policy["taxonomy_version"],
        "annotation_policy": policy["version"],
        "annotation_policy_sha256": sha(POLICY),
        "pilot": pilot,
        "synthetic_only": True,
        "message_roles": "user_only",
        "split": "test",
        "generation": "authored_scenario_templates_with_seeded_contact_values",
        "seed": SEED + pilot,
        "benchmark_ready": False,
        "content_review": "pending_independent_review",
        "source_code": {
            name: sha(ROOT / name)
            for name in (
                "tools/build_long_session_corpus.py", "tools/long_session_scenarios.py",
                "tools/long_session_details.py", "tools/build_session_benchmark.py",
            )
        },
        "summary": summary,
        "files": {name: sha(output / name) for name in FILES},
    })
    return summary


def verify(output):
    manifest = read(output / "manifest.json")
    if set(manifest["files"]) != set(FILES) or any(
        sha(output / name) != manifest["files"][name] for name in FILES
    ):
        raise ValueError("Состав пакета или контрольные суммы изменились")
    if sha(POLICY) != manifest["annotation_policy_sha256"]:
        raise ValueError("Политика разметки корпуса отличается от текущей")
    target = read(output / TARGET)
    if target["version"] != manifest["version"] or target["label_policy_version"] != manifest["annotation_policy"]:
        raise ValueError("Версия эталона отличается от манифеста")
    summary = describe(read(output / INPUT), target["records"], manifest["pilot"])
    if json.dumps(summary, sort_keys=True) != json.dumps(manifest["summary"], sort_keys=True):
        raise ValueError("Сводка не воспроизводится")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pilot", action="store_true")
    mode.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / "data") or output == ROOT / "data":
        parser.error("Каталог корпуса должен находиться внутри data/")
    summary = verify(output) if args.verify_only else build(output, args.pilot)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

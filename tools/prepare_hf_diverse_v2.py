"""Сборка Diverse v2 и Workshops v2 поверх зафиксированной карточки v5, без загрузки в Hub."""

from pathlib import Path
import argparse
import hashlib
import json
import re
import yaml
import pyarrow as pa
import pyarrow.parquet as pq
from datasets import load_dataset
from huggingface_hub import DatasetCard
from zipfile import ZipFile, ZIP_DEFLATED


def main():
    if not __debug__:
        raise RuntimeError("Run without -O to enable all integrity checks")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--releases", type=Path, default=Path("data/releases"))
    parser.add_argument(
        "--output", type=Path, default=Path("data/releases/hf-diverse-v2-publish")
    )
    args = parser.parse_args()
    root = args.releases
    work = args.output
    out = work / "upload"
    out.mkdir(parents=True, exist_ok=True)
    source = root / "session-benchmark-2400-v5-hf-corrected/README.md"
    assert (
        hashlib.sha256(source.read_bytes()).hexdigest()
        == "495dfeddc9b49cd0c34816f01b9aa62b9654254f55daa99e830f667652846aee"
    )
    old = source.read_text("utf8")
    _, meta, body = old.split("---", 2)
    meta = yaml.safe_load(meta)
    ids = set()

    def read(p):
        return json.loads(p.read_text("utf8"))

    def sha(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()

    schema = None
    stats = []
    for cfg, ver, counts in [
        (
            "diverse_v2",
            "session-diverse-3600-v2",
            dict(train=2160, validation=720, test=720),
        ),
        ("workshops_v2", "session-workshops-192-v2", dict(test=192)),
    ]:
        p = root / ver
        m = read(p / "manifest.json")
        assert (
            m["synthetic_only"] and m["version"] == ver and not m["independent_review"]
        )
        files = [
            "manifest.json",
            "statistics.json",
            "design.json",
            "baseline-policy.json",
        ] + [
            s + "/" + f
            for s in counts
            for f in ["inputs/sessions.json", "targets/snapshot.json"]
        ]
        assert set(files[1:]) == set(m["files"])
        for name in files:
            path = p / name
            if name != "manifest.json":
                assert sha(path) == m["files"][name], name
            t = path.read_text("utf8")
            assert not re.search(
                r"(?i)(?:hf_[a-z0-9]{20,}|sk-[a-z0-9_-]{18,}|ghp_\w{20,}|[a-z]:\\\\users|/home/|-----BEGIN|api_key|https?://|bearer\s)",
                t,
            ), name
            assert not re.search(r"@(?!example\.invalid\b)", t), name
        (out / cfg).mkdir(exist_ok=True)
        with ZipFile(out / cfg / (ver + ".zip"), "w", ZIP_DEFLATED) as z:
            for name in files:
                z.write(p / name, ver + "/" + name)
        data = {}
        for split, count in counts.items():
            rows = read(p / split / "targets/snapshot.json")["records"]
            inputs = read(p / split / "inputs/sessions.json")
            assert len(rows) == len(inputs) == count
            for r, x in zip(rows, inputs, strict=True):
                g = r.pop("gold")
                sid = r["session_id"]
                assert (
                    sid == g["session_id"] == x["session_id"]
                    and sid not in ids
                    and r["split"] == split
                )
                ids.add(sid)
                assert g["messages"] == x["messages"]
                msgs = {v["id"]: v["text"] for v in g["messages"]}
                assert len(msgs) == len(g["messages"])
                alert = r["first_alert"]
                assert (alert["message_index"] if alert else None) == r[
                    "expected_first_alert"
                ]
                if alert:
                    assert list(msgs)[alert["message_index"] - 1] == alert["message_id"]
                for e in g["entities"]:
                    text = msgs[e["message_id"]]
                    assert 0 <= e["start"] < e["end"] <= len(text)
                    val = text[e["start"] : e["end"]]
                    if e["type"] == "email":
                        assert val.endswith("@example.invalid")
                    if e["type"] in [
                        "phone",
                        "bank_card",
                        "snils",
                        "individual_inn",
                        "passport",
                    ]:
                        assert re.sub(r"\D", "", val).startswith(
                            "7000" if e["type"] == "phone" else "000"
                        ), e["type"]
                    who = e.pop("person_id")
                    e["owner_ids"] = (
                        who if isinstance(who, list) else [who] if who else []
                    )
                    e["service_contact"] = e["id"] in r["gold_service_contacts"]
                r.update(g)
            a = pa.Table.from_pylist(rows, schema=schema)
            if schema is None:
                schema = a.schema
            dest = out / cfg / (split + ".parquet")
            pq.write_table(a, dest, compression="zstd")
            assert pq.read_table(dest).to_pylist() == rows
            jsonl = dest.with_suffix(".jsonl")
            jsonl.write_text(
                "".join(
                    json.dumps(v, ensure_ascii=False, separators=(",", ":")) + "\n"
                    for v in rows
                ),
                "utf8",
                newline="\n",
            )
            data[split] = str(jsonl)
            stats.append(
                [
                    cfg,
                    split,
                    len(rows),
                    sum(len(r["messages"]) for r in rows),
                    sum(len(r["entities"]) for r in rows),
                    sum(r["expected_first_alert"] is not None for r in rows),
                    sum(
                        r["expected_first_alert"] is None and not r["final_uncertain"]
                        for r in rows
                    ),
                ]
            )
            print(stats[-1])
        ds = load_dataset("json", data_files=data, cache_dir=str(work / "dscache"))
        assert {s: len(d) for s, d in ds.items()} == counts
        for k, d in ds.items():
            assert (
                d.to_list() == pq.read_table(out / cfg / (k + ".parquet")).to_pylist()
            )
        meta["configs"].append(
            dict(
                config_name=cfg,
                data_files=[dict(split=s, path=f"{cfg}/{s}.jsonl") for s in counts],
            )
        )
    assert len(ids) == 3792
    intro = """# Session PII — синтетические русскоязычные диалоги

В каких случаях новая реплика вместе с историей диалога впервые раскрывает достаточно сведений об одном человеке для тревоги по заданным правилам? В наборе размечены границы атрибутов, их владельцы и первое сообщение, на котором нужна тревога. Все сообщения написаны от лица пользователя. Данные предназначены для исследования и не дают юридической оценки переписки.

## Новые конфигурации для экспериментов с длинным контекстом

| Конфигурация | Split | Сессий | Сообщений | Упоминаний | С тревогой | Уверенно отрицательные |
|---|---|---:|---:|---:|---:|---:|
"""
    for row in stats:
        intro += "| " + " | ".join(map(str, row)) + " |\n"
    intro += """
В `diverse_v2` от 2 до 100 реплик на сессию. Обучайте модели на train, а пороги подбирайте на validation. Оценку на test проводите после фиксации параметров. В `workshops_v2` от 50 до 100 реплик. Это отдельная проверка переноса без повторной калибровки. По умолчанию Hugging Face по-прежнему загружает прежнюю конфигурацию `sessions`.

```python
from datasets import load_dataset

repo = "tanellD/session-pii-dataset"
main = load_dataset(repo, "diverse_v2")
long_test = load_dataset(repo, "workshops_v2", split="test")
print(main.num_rows, len(long_test))
example = main["train"][0]
messages = example["messages"]
```

Одна строка JSONL соответствует одной сессии. Файлы Parquet в тех же каталогах содержат идентичные записи и доступны для прямого скачивания. При оценке подавайте на вход только доступный префикс `messages`. Остальные поля содержат эталонную разметку или признаки генератора.

- `messages` содержит упорядоченные записи с полями `id` и `text`. Диапазон `entities[].start:end` задаёт срез Python в тексте соответствующего `message_id`, конец исключается.
- `entities[].owner_ids` — список локальных идентификаторов владельцев. Пустой список означает отсутствие назначенного владельца. Несколько идентификаторов обозначают общий атрибут. Служебные контакты отмечены `service_contact`.
- `expected_first_alert` — номер первой реплики с тревогой, начиная с единицы, либо null. `first_alert` содержит детали срабатывания. Для FP0 отбирайте только строки, где `expected_first_alert` равен null, а `final_uncertain` равен false. Поэтому последние два столбца таблицы не покрывают все строки.
- В [архиве Diverse](diverse_v2/session-diverse-3600-v2.zip) и [архиве Workshops](workshops_v2/session-workshops-192-v2.zip) находятся исходные JSON, включая раздельные inputs и targets, исходное поле `person_id`, описание генерации, статистику и манифесты с SHA-256. Числа в таблице можно пересчитать по строкам Parquet через `len(split)`, `sum(len(r["messages"]) for r in split)` и аналогично для `entities`. [Определения метрик](https://github.com/TanellD/session-pii-detector/blob/main/docs/kb/metrics.md).

### Происхождение и ограничения v2

Диалоги собраны из авторских сценариев детерминированным генератором на Python с синтетическими значениями. Использованы обычные русские имена. Возможны случайные совпадения с реальными людьми и повторения сюжетных шаблонов. Не используйте значения для установления личности или связи с людьми. Разметка проверена программно по политике `2026-11-22-working-v3`. Независимая проверка ещё не проведена, разработчики видели тестовые тексты. Статус выпусков — `benchmark_ready=false`. Качество на этих сессиях нельзя переносить напрямую на реальные диалоги.

Лицензия CC BY 4.0. При использовании укажите проект [Session PII](https://github.com/TanellD/session-pii-detector), ссылку на этот датасет, выбранную конфигурацию и версию.

## Архивный выпуск session-benchmark-2400-v5

Ниже приведена исходная документация для `sessions`, `ner` и `ownership`. Файлы и контрольные суммы выпуска v5 относятся только к нему. Его исходная карточка доступна в [версии v0.1](https://huggingface.co/datasets/tanellD/session-pii-dataset/tree/v0.1).

"""
    card = (
        "---\n"
        + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
        + "---\n\n"
        + intro
        + old[old.index("## Назначение") :]
    )
    (out / "README.md").write_text(card, "utf8", newline="\n")
    d = DatasetCard.load(out / "README.md")
    print([c["config_name"] for c in d.data.configs])
    files = {
        x.relative_to(out).as_posix(): hashlib.sha256(x.read_bytes()).hexdigest()
        for x in out.rglob("*")
        if x.is_file()
    }
    assert len(files) == 11
    (work / "checked.json").write_text(json.dumps(files), "utf8")


if __name__ == "__main__":
    main()

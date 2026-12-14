"""Экспериментальный локальный линкер GLiNER2.5 Decide без дообучения."""
import math
from pathlib import Path
import re
from threading import Lock

from .components import LinkResult

TASK = "Кому принадлежат два выделенных атрибута?"
LABELS = ("одному человеку", "разным людям")
CUTOFF = 0.15
BOUNDARY = re.compile(r"(?<=[.?!])\s+|\n")


def masked_sentences(text, candidates):
    # Сохраняем позицию выделения даже при повторе типа или буквальном «[phone]».
    parts, positions, cursor, length = [], [], 0, 0
    for span in candidates:
        if not cursor <= span.start < span.end <= len(text):
            raise ValueError("Expected normalized non-overlapping candidates")
        prefix = text[cursor:span.start]
        parts.extend((prefix, span.type))
        length += len(prefix)
        positions.append((length, length+len(span.type)))
        length += len(span.type)
        cursor = span.end
    masked = "".join(parts) + text[cursor:]
    start = 0
    boundaries = iter(BOUNDARY.finditer(masked))
    boundary = next(boundaries, None)
    for left, right in positions:
        while boundary and boundary.end() <= left:
            start = boundary.end()
            boundary = next(boundaries, None)
        end = boundary.start() if boundary else len(masked)
        yield f"{masked[start:left]}[{masked[left:right]}]{masked[right:end]}"


class GLiNER25Linker:
    context_window = 0

    def __init__(self, score):
        self.score = score

    def link(self, message, candidates, known_facts):
        if not candidates:
            return LinkResult(())
        quotes = tuple(masked_sentences(message.text, candidates))
        past = [(f.person_id, f.linker_evidence) for f in known_facts
                if isinstance(f.person_id, str) and f.linker_evidence]
        taken = {f.person_id for f in known_facts if isinstance(f.person_id, str)}
        owners = []
        for quote in quotes:
            best, owner = -1., None
            if past:
                texts = [f"1. {old}\n2. {quote}" for _, old in past]
                by_person = {}
                for (person, _), score in zip(past, self.score(texts), strict=True):
                    if not math.isfinite(score) or not 0 <= score <= 1:
                        raise ValueError("Invalid GLiNER2.5 score")
                    by_person[person] = max(by_person.get(person, 0.), score)
                owner = max(by_person, key=by_person.get)
                best = by_person[owner]
            if best < CUTOFF:
                n = len(taken)
                while f"p{n}" in taken:
                    n += 1
                owner = f"p{n}"
                taken.add(owner)
            owners.append(owner)
            past.append((owner, quote))
        return LinkResult(tuple(owners), evidence=quotes)


def load_linker(directory):
    if not directory or not Path(directory).is_dir():
        raise ValueError("PII_GLINER25_DIR must point to a local Decide checkpoint")
    import torch
    from gliner2 import AutoExtractor

    model = AutoExtractor.from_pretrained(str(Path(directory).resolve()), map_location="cpu",
                                          local_files_only=True).eval()
    lock = Lock()

    def score(texts):
        with lock, torch.inference_mode():
            results = model.batch_classify_text(texts, {TASK: list(LABELS)}, batch_size=8,
                                                include_confidence=True)
        for result in results:
            pred = result[TASK]
            index = LABELS.index(pred["label"])
            yield 1-pred["confidence"] if index else pred["confidence"]

    return GLiNER25Linker(score)

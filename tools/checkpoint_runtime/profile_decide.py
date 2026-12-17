"""Локальный Decide с профилями. Состояние возвращается вызывающему сервису."""
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
from threading import Lock

from tools.russian_profile_linker import ProfileLinker
if __package__ == 'tools.checkpoint_runtime':
    from session_pii.components import LinkResult
    from session_pii.risk import NAME_PARTS, RiskEvaluator, RiskPolicy
else:
    # Архивный стенд загружает свою версию API как отдельный пакет.
    from .components import LinkResult
    from .risk import NAME_PARTS, RiskEvaluator, RiskPolicy

TASK = "Кому принадлежат два выделенных атрибута?"
LABELS = ("одному человеку", "разным людям")
NAMES = {"first_name", "last_name", "patronymic", "person"}
BOUNDARY = re.compile(r"(?<=[.?!])\s+|\n")


def owners(value):
    if value is None:
        return ()
    return (value,) if isinstance(value, str) else tuple(value)


def quotes(text, spans):
    """Значения контактов заменяются типами ещё до формирования контекста."""
    chunks, ranges = [], []
    pos = offset = 0
    for e in spans:
        if not pos <= e.start < e.end <= len(text):
            raise ValueError("Expected normalized non-overlapping spans")
        prefix = text[pos:e.start]
        value = text[e.start:e.end] if e.type in NAMES else e.type
        chunks.extend((prefix, value))
        offset += len(prefix)
        ranges.append((offset, offset + len(value)))
        offset += len(value)
        pos = e.end
    masked = ''.join(chunks) + text[pos:]
    start = 0
    boundaries = iter(BOUNDARY.finditer(masked))
    boundary = next(boundaries, None)
    for left, right in ranges:
        while boundary and boundary.end() <= left:
            start = boundary.end()
            boundary = next(boundaries, None)
        end = boundary.start() if boundary else len(masked)
        yield f"{masked[start:left]}[{masked[left:right]}]{masked[right:end]}"


@dataclass(frozen=True, repr=False)
class History:
    profiles: tuple = ()
    previous: str = ''
    # Цитата, владельцы по ролям, фактически назначенные владельцы.
    facts: tuple = ()


def choose(history, scores, hint, index, cutoff, margin):
    if not hint:
        return ()
    groups = {}
    for (_, prior, assigned), score in zip(history, scores, strict=True):
        if not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError("Invalid Decide score")
        combined = .6 * score + .4 * bool(set(prior).intersection(hint))
        for owner in assigned:
            groups.setdefault(owner, []).append(combined)
    ranking = sorted(((sum(v)/len(v), k) for k,v in groups.items()), key=lambda x: -x[0])
    if len(hint) > 1:
        result = [k for _, k in ranking[:2]]
        while len(result) < 2:
            result.append(f'p{index}-{len(result)}')
        return tuple(result)
    if not ranking or ranking[0][0] < cutoff:
        return (f'p{index}',)
    if len(ranking) > 1 and ranking[0][0] - ranking[1][0] < margin:
        return ()
    return (ranking[0][1],)


class DecideProfile:
    def __init__(self, profile, score, cutoff, margin):
        if not (0 <= cutoff <= 1 and 0 <= margin <= 1):
            raise ValueError("Invalid thresholds")
        self.profile, self.score = profile, score
        self.cutoff, self.margin = cutoff, margin

    def advance(self, message, candidates, state=None):
        state = state or History()
        roles = self.profile.session()
        roles.previous = state.previous
        roles.profiles = {k:set(words) for k,words in state.profiles}
        spans = [dict(message_id=message.message_id, type=e.type, start=e.start, end=e.end)
                 for e in candidates]
        hints = roles.step(message.text, spans)
        facts = list(state.facts)
        ids, flags = [], []
        for hint, quote in zip(hints, quotes(message.text, candidates), strict=True):
            prior = owners(hint['person_id'])
            scores = self.score([f'1. {old}\n2. {quote}' for old,_,_ in facts]) if facts and prior else ()
            assigned = choose(facts, scores, prior, len(facts), self.cutoff, self.margin)
            ids.append(assigned[0] if len(assigned)==1 else assigned or None)
            flags.append(bool(hint['service_contact']))
            facts.append((quote, prior, assigned))
        result = LinkResult(tuple(ids), service_contacts=tuple(flags))
        return result, History(tuple((k,frozenset(v)) for k,v in roles.profiles.items()),
                               roles.previous, tuple(facts))


def merge_adapter(model, adapter):
    """Слияние с исходными Q/V на CPU один раз при загрузке."""
    import torch
    expected = {k for k,_ in model.named_modules() if k.startswith('encoder.encoder.layer.')
                and int(k.split('.')[3])>=8 and k.endswith(('query_proj','value_proj'))}
    if not expected or set(adapter['lora']) != expected or adapter['identity']['scale'] != 2:
        raise ValueError('Unexpected adapter layout')
    with torch.no_grad():
        for name,(a,b) in adapter['lora'].items():
            weight = model.get_submodule(name).weight
            if a.shape != (8,weight.shape[1]) or b.shape != (weight.shape[0],8):
                raise ValueError('Unexpected adapter dimensions')
            weight.addmm_(b,a,alpha=2)


def scorer(model):
    import torch
    lock = Lock()

    def score(texts):
        with lock, torch.inference_mode():
            output = model.batch_classify_text(texts,{TASK:list(LABELS)},batch_size=8,include_confidence=True)
        return [r[TASK]['confidence'] if LABELS.index(r[TASK]['label'])==0 else
                1-r[TASK]['confidence'] for r in output]
    return score


class ProfileRiskEvaluator(RiskEvaluator):
    """Совместимость с нормализацией, на которой калибруется пакет (197ba73)."""
    @staticmethod
    def _value(fact):
        if fact.type in {'phone', 'passport', 'snils', 'individual_inn', 'bank_card'}:
            digits = ''.join(c for c in fact.value if c.isdecimal())
            if fact.type == 'phone' and len(digits) == 11 and digits.startswith('8'):
                return '7' + digits[1:]
            return digits
        return ' '.join(fact.value.split()).casefold()

    def _kinds(self, personal, unknown):
        if unknown:
            return [k for k, _ in dict.fromkeys((f.type, self._value(f)) for f in personal)]
        parts = {self._value(f) for f in personal if f.type in NAME_PARTS}
        tokens = {word for part in parts for word in part.split()}
        return list(dict.fromkeys(f.type for f in personal if f.type != 'person' or not (
            self._value(f) in parts or (tokens and set(self._value(f).split()) <= tokens))))


def configured_linker():
    import torch
    from gliner2 import AutoExtractor
    bundle = Path(os.environ['PII_PROFILE_BUNDLE'])
    cfg = json.loads((bundle/'linker.json').read_text(encoding='utf8'))
    model = AutoExtractor.from_pretrained(os.environ['PII_GLINER25_DIR'],map_location='cpu',
                                          local_files_only=True).eval()
    model.classifier.load_state_dict(torch.load(bundle/'head.pt',map_location='cpu',weights_only=True))
    if cfg['lora']:
        merge_adapter(model,torch.load(bundle/'adapter.pt',map_location='cpu',weights_only=True))
    profile = ProfileLinker(json.loads((bundle/'profile.json').read_text(encoding='utf8')))
    policy = RiskPolicy.model_validate_json((bundle/'risk.json').read_text(encoding='utf8'))
    return DecideProfile(profile,scorer(model),cfg['cutoff'],cfg['margin']), ProfileRiskEvaluator(policy)

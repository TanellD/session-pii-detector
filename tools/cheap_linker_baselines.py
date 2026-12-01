"""Локальные линкеры для сравнительного эксперимента."""

import re


IDENTIFYING_NAMES = {"first_name", "person"}
CONTACTS = {"phone", "email"}
SENTENCE = re.compile(r"[.!?;]\s+|\n")
CLAUSE = re.compile(r",\s+|[.!?;]\s+|\n")
SELF = re.compile(
    r"\b(?:мо[йяеёию]|меня зовут|мне(?: сейчас)?|я(?: работаю| живу| зовусь)?)\b"
)
SERVICE = re.compile(r"\b(?:поддержк\w*|при[её]мн\w*|самого сервиса|горячей линии|служебн\w*)\b")
UNKNOWN = re.compile(r"\b(?:без подписи|не знаю|неизвестн\w*|на старой бумажке|чья|чей)\b")
OTHER = re.compile(r"\b(?:втор(?:ой|ого|ая|ую)|трет(?:ий|ья|ьего)|друг(?:ой|ого|ая|ую)|его|е[её])\b")
SHARED = re.compile(r"\b(?:общ(?:ий|им|ему|ие|ая|ую|ем)|мы оба|мы обе|у обоих|у обеих)\b")


def _text(value):
    return " ".join(value.casefold().replace("ё", "е").split())


def _mentions(text, names):
    tokens = set(re.findall(r"\b\w+\b", text))
    return {
        person for name, person in names
        if all(token in tokens for token in name.split())
    }


def _speaker(people, history, *, use_oldest):
    confirmed = set()
    earliest = {}
    for profile in people:
        person = profile["person_id"]
        for fact in profile["facts"]:
            number = fact.get("message_id")
            if number is None:
                continue
            earliest[person] = min(earliest.get(person, number), number)
            value = _text(fact["value"])
            body = history.get(number, "")
            position = body.find(value) if value else -1
            if position >= 0 and SELF.search(_text(CLAUSE.split(body[:position])[-1])):
                confirmed.add(person)
    if len(confirmed) == 1:
        return next(iter(confirmed))
    if use_oldest and not confirmed and earliest:
        first = min(earliest.values())
        oldest = [p for p, number in earliest.items() if number == first]
        if len(oldest) == 1:
            return oldest[0]
    return None


def _context(request, *, use_oldest):
    body = request["message"]["text"]
    people = request["known_people"]
    names = [
        (_text(f["value"]), p["person_id"])
        for p in people for f in p["facts"]
        if f["type"] in IDENTIFYING_NAMES and _text(f["value"])
    ]
    history = {
        m["message_id"]: m["text"].casefold().replace("ё", "е")
        for m in request["previous_messages"]
    }
    speaker = _speaker(people, history, use_oldest=use_oldest)
    next_person = 0
    assignments = {}
    last_anchor, previous_candidate = [], None
    for c in sorted(request["candidates"], key=lambda row: row["start"]):
        prefix = body[:c["start"]]
        sentence = _text(SENTENCE.split(prefix)[-1])
        clause = _text(CLAUSE.split(prefix)[-1])
        suffix = _text(SENTENCE.split(body[c["end"]:], maxsplit=1)[0])
        nearby = clause + " " + suffix
        between = body[previous_candidate["end"]:c["start"]] if previous_candidate else ""
        if SENTENCE.search(between):
            last_anchor = []
        explicit_self = bool(SELF.search(clause))
        service = c["type"] in CONTACTS and bool(SERVICE.search(nearby)) and not explicit_self
        linked = []
        if service or UNKNOWN.search(nearby):
            pass
        elif c["type"] in CONTACTS | {"address"} and SHARED.search(sentence):
            confirmed = _mentions(sentence, names) | ({speaker} if speaker else set())
            if len(confirmed) >= 2:
                linked = sorted(confirmed)
            elif re.search(r"\b(?:оба|обе|обоих|обеих)\b", sentence) and len(people) == 2:
                linked = sorted(p["person_id"] for p in people)
        elif explicit_self:
            if speaker is None and not people:
                next_person += 1
                speaker = f"new:{next_person}"
            if speaker:
                linked = [speaker]
        elif c["type"] in IDENTIFYING_NAMES:
            value = _text(c["value"])
            matches = {person for name, person in names if value and name == value}
            if len(matches) == 1:
                linked = sorted(matches)
            elif not matches:
                next_person += 1
                linked = [f"new:{next_person}"]
        elif last_anchor and not OTHER.search(clause):
            linked = last_anchor
        elif not OTHER.search(clause):
            matches = _mentions(clause, names)
            if len(matches) == 1:
                linked = sorted(matches)
        last_anchor = linked if linked and not service else []
        previous_candidate = c
        assignments[c["candidate_id"]] = dict(
            candidate_id=c["candidate_id"], owners=linked, service_contact=service
        )
    return {"assignments": [assignments[c["candidate_id"]] for c in request["candidates"]]}


def context_rules(request):
    """Использовать локальные языковые признаки и явные ссылки в истории."""
    return _context(request, use_oldest=False)


def context_rules_backoff(request):
    """При явном «мой» использовать самый ранний однозначный профиль вне окна."""
    return _context(request, use_oldest=True)


def all_unknown(request):
    return {'assignments': [dict(candidate_id=c['candidate_id'], owners=[], service_contact=False)
                            for c in request['candidates']]}


def one_person(request):
    person = request['known_people'][0]['person_id'] if request['known_people'] else 'new:1'
    return {'assignments': [dict(candidate_id=c['candidate_id'], owners=[person], service_contact=False)
                            for c in request['candidates']]}

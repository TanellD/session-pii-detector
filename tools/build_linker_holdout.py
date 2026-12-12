"""Новые авторские минимальные пары для проверки замороженных линкеров #56."""

import argparse
from pathlib import Path
import random

from build_long_session_corpus import (
    BASELINE, INPUT, POLICY, ROOT, RUNTIME_POLICY, SCHEMA, TARGET, Calculator,
    check_labels, contact_profiles, materialize, name_pool, read, sha, write,
)
from ownership import owner_ids

VERSION = 'linker-contact-pairs-v1'
# Общая завязка и два продолжения. Ожидаемый алерт задаётся до проверки калькулятором.
PAIRS = (
    ('repair', 'По ремонту можно позвонить мне на [[a:phone]].',
     'Квитанцию пришлите мне на [[a:email]].',
     'Квитанцию ждёт мастер на своей почте [[b:email]].'),
    ('library', 'Абонемент продлевает моя сестра, её почта [[a:email]].',
     'Если письмо вернётся, позвоните ей по номеру [[a:phone]].',
     'Если письмо вернётся, позвоните мне по номеру [[b:phone]].'),
    ('workshop', 'За двоих заплачу я. Наш с напарником общий номер [[ab:phone]].',
     'Билет напарника отправьте ему на [[b:email]].',
     'Вопросы по оплате принимает касса, служебная почта [[s:email]].'),
    ('printing', 'Макет согласует редактор, его телефон [[a:phone]].',
     'У дизайнера почта [[b:email]], а у редактора [[a:email]].',
     'У дизайнера почта [[b:email]], а у верстальщика [[c:email]].'),
    ('lease', 'Арендатор указал для связи [[a:email]].',
     'Его же номер для согласования времени [[a:phone]].',
     'Телефон из соседней строки [[u:phone]], чей он, пока непонятно.'),
    ('delivery', 'У курьера номер [[a:phone]]. У получателя другой, [[b:phone]].',
     'Получатель попросил копию накладной на свой адрес [[b:email]].',
     'Копия нужна отправителю на его адрес [[c:email]].'),
)


def build(output):
    rng = random.Random(20261212)
    names = name_pool(rng)
    calculator = Calculator(policy_only=True)
    records = []
    for family, opening, positive, negative in PAIRS:
        for ending, alert in ((positive, 2), (negative, None)):
            messages, entities, services, controls = materialize(
                [opening, ending], contact_profiles(rng, names)
            )
            sid = f'contacts-{rng.getrandbits(48):012x}'
            owners = {owner for entity in entities for owner in owner_ids(entity['person_id'])}
            doc = dict(schema_version=SCHEMA, session_id=sid, messages=messages, entities=entities,
                       case_flags=dict(is_example=False, annotation_uncertain=False, clarification_reason=None))
            row = dict(session_id=sid, split='test', family=family, length_group='short',
                       people_count=len(owners), expected_first_alert=alert, gold=doc,
                       gold_service_contacts=services, negative_controls=controls)
            result = check_labels(row, calculator)
            row['final_uncertain'] = result['messages'][-1]['annotation_uncertain']
            records.append(row)
    rng.shuffle(records)
    output.mkdir(parents=True)
    write(output / INPUT, [dict(session_id=r['session_id'], messages=r['gold']['messages']) for r in records])
    write(output / TARGET, dict(version=VERSION, records=records))
    write(output / BASELINE, read(RUNTIME_POLICY))
    write(output / 'manifest.json', dict(
        version=VERSION, synthetic_only=True, split='test', benchmark_ready=False,
        independent_human_review=False, annotation_policy_sha256=sha(POLICY),
        files={name: sha(output / name) for name in (INPUT, TARGET, BASELINE)},
    ))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(ROOT / 'data') or args.output.exists():
        parser.error('Use a new directory under data/')
    build(args.output)

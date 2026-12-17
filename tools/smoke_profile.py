"""HTTP-проверка двух сессий с локальными моделями. Только синтетика."""
import argparse
import json
from urllib.request import Request, urlopen
from uuid import uuid4


def run(base, example=False):
    def call(path, body=None):
        req = Request(base.rstrip('/') + path,
                      data=json.dumps(body).encode() if body is not None else None,
                      headers={'Content-Type': 'application/json'})
        with urlopen(req, timeout=90) as resp:
            return json.load(resp)

    ready = call('/readyz')
    assert ready['linker_mode'] == 'profile' and ready['mode'] == 'gliner'
    assert ready['policy_version'] == 'joint-owner-v1'

    def send(state, index, text, kind):
        body = dict(session_id=state['session_id'], session_epoch=state['session_epoch'],
                    expected_state_version=index-1, message=dict(message_id=index, text=text))
        result = call('/v1/analyze', body)
        assert result == call('/v1/analyze', body)
        assert result['state_version'] == index and result['verdict']['coverage_complete']
        items = [e for e in result['entities'] if e['type'] == kind]
        assert len(items) == 1, [e['type'] for e in result['entities']]
        return items[0]['person_id'], result['verdict']

    if example:
        # Идентификаторы печатаем для диагностики, не считаем текущую ошибку эталоном.
        for pronoun in ('моя', 'её'):
            state = call('/v1/sessions', dict(session_id='demo-'+uuid4().hex))
            for index, text in enumerate((
                'Я Анна, хочу записаться на курс.', 'Со мной придёт сестра Вера.',
                'Давайте на субботу.', 'Моя фамилия Орлова.',
                f'Вот {pronoun} почта для материалов — course@example.invalid.',
            ), 1):
                result = call('/v1/analyze', dict(
                    session_id=state['session_id'], session_epoch=state['session_epoch'],
                    expected_state_version=index-1, message=dict(message_id=index, text=text)))
                assert result['verdict']['coverage_complete']
                print(pronoun, index, [(e['type'], e['person_id']) for e in result['entities']],
                      result['verdict']['first_alert_message_id'])
        return

    a, b = [call('/v1/sessions', dict(session_id='demo-'+uuid4().hex)) for _ in range(2)]
    owner, first = send(a, 1, 'Мой телефон +7 (000) 000-00-00.', 'phone')
    _, other = send(b, 1, 'Моя почта demo@example.invalid.', 'email')
    same, joined = send(a, 2, 'Моя почта demo@example.invalid.', 'email')
    assert owner and same == owner
    assert not first['session_alert'] and not other['session_alert']
    assert joined['first_alert_message_id'] == 2
    reset = call('/v1/sessions/'+a['session_id']+'/reset',
                 dict(session_epoch=a['session_epoch'], expected_state_version=2))
    assert reset['session_epoch'] != a['session_epoch']
    _, after = send(reset, 1, 'Моя почта demo@example.invalid.', 'email')
    assert not after['session_alert']
    print('OK: profile, same owner, first alert at 2, isolation, retry, reset')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8000')
    parser.add_argument('--example', action='store_true')
    args = parser.parse_args()
    run(args.url, args.example)

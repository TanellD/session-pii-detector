"""Сборка редактируемой презентации MVP из проверяемых агрегатов отчётов."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'deliverables/03-mvp-2026-12-04'
BASE = '55f77227d6e88e23237df364f0d81d41d265840d'
REPO = 'https://github.com/TanellD/session-pii-detector'
LOAD_COMMIT = '7ee0a9f5e0738d7fc33544d3b6605ee865072c03'
LOAD_REPORT = 'docs/experiments/2026-12-02-gliner-load-matrix.md'


def export_load_evidence(path):
    """Пересчёт опубликованной таблицы Олеси; исходные JSON не подменяются."""
    runs = []
    for line in path.read_text(encoding='utf-8').splitlines():
        cells = [cell.strip() for cell in line.strip('|').split('|')]
        if len(cells) != 9 or cells[0] not in {'short', 'mixed', 'long'}:
            continue
        try:
            latency = [float(value) for value in cells[6].split('/')]
            if len(latency) != 4:
                continue
            runs.append(dict(profile=cells[0], concurrency=int(cells[1]),
                             repeat=int(cells[2]), successes=int(cells[4]),
                             rps=float(cells[5]), p95_ms=latency[1], tail=int(cells[8])))
        except ValueError:
            continue
    if len(runs) != 18:
        raise ValueError('Expected 18 runs in the pinned Olesya report')
    expected = {(profile, concurrency, repeat) for profile in ('short', 'mixed', 'long')
                for concurrency in (1, 4, 8) for repeat in (1, 2)}
    if {(run['profile'], run['concurrency'], run['repeat']) for run in runs} != expected:
        raise ValueError('Published load matrix has missing or duplicate combinations')
    return dict(author='Олеся', date='2026-12-02',
                source_url=f'{REPO}/blob/{LOAD_COMMIT}/{LOAD_REPORT}',
                source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                provenance='Published Markdown table; raw run JSON not available locally',
                dataset='session-alerts-v3; long uses synthetic fallback',
                detector='regex + urchade/gliner_multi-v2.1, adapter v2',
                linker_mode='bypass', duration_seconds=60, warmup_sessions_per_run=3,
                host='Ryzen 5 3500U, 8 GiB RAM; Docker daemon ~3.3 GiB',
                reported_window_errors=0, reported_window_timeouts=0, runs=runs)


def load_groups(load):
    groups = []
    for concurrency in (1, 4, 8):
        runs = [run for run in load['runs'] if run['concurrency'] == concurrency]
        if len(runs) != 6:
            raise ValueError('Expected six load runs per concurrency')
        groups.append(dict(concurrency=concurrency,
                           mean_rps=mean(run['rps'] for run in runs),
                           mean_p95_ms=mean(run['p95_ms'] for run in runs),
                           successes=sum(run['successes'] for run in runs)))
    return groups


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def export_evidence(run, dataset):
    """Только агрегаты, без сообщений, спанов, владельцев и ответов моделей."""
    summary = read(run / 'online-summary.json')
    report = read(run / 'calibration/report.json')
    manifest = read(dataset / 'manifest.json')
    splits = {}
    for split in ('train', 'validation', 'test'):
        value = read(dataset / split / 'sessions.json')
        splits[split] = len(value['sessions'] if isinstance(value, dict) else value)
    policies = {}
    for name in ('baseline', 'thresholds_only'):
        result = report['results'][name]
        policies[name] = {
            'policy': {k: result['policy'][k] for k in ('person_threshold', 'unknown_threshold')},
            'timely': result['validation']['timely'],
            'session': result['validation']['session'],
        }
    files = [run / 'online-summary.json', run / 'calibration/report.json', dataset / 'manifest.json']
    files += [dataset / split / 'sessions.json' for split in splits]
    return {
        'service_commit': BASE,
        'dataset': {k: manifest[k] for k in ('version', 'benchmark_ready', 'independent_human_review', 'annotation_source')},
        'splits': splits,
        'coverage': {k: summary[k] for k in ('total', 'completed', 'unresolved_failures', 'failure_reasons')},
        'ner': summary['ner_extraction']['micro'],
        'linker': summary['partial_metrics']['linker'],
        'calibration': policies,
        'evidence_files': [{'name': p.parent.name + '/' + p.name, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in files],
        'limitations': ['Synthetic templates, no independent human review', 'Calibration on successful validation subset; no independent test result', 'Pairwise excludes gold-unknown owners and unmatched spans'],
    }


def pct(value):
    return f'{value * 100:.2f}'.replace('.', ',') + '%'


def build_pages(kit, evidence):
    Page = kit.Page
    BLUE, INK, GREY, WHITE = kit.BLUE, kit.INK, kit.GREY, kit.WHITE
    PALE, GREEN, AMBER, RED = 'E8EDFF', 'E4F1EB', 'FFF0D8', 'B23E40'
    pages = []

    def page(title, label, notes):
        p = Page(title, notes)
        p.text(80, 40, 1430, label.upper(), 21, GREY, True)
        p.text(80, 95, 1430, title, 47, INK, True)
        p.box(80, 180, 95, 5, BLUE)
        p.box(80, 833, 1440, 2, kit.BORDER)
        p.text(80, 853, 1320, 'SESSION PII  /  MVP 04.12.2026  /  КАЧЕСТВО 27.11 · НАГРУЗКА 02.12', 18, GREY)
        p.text(1455, 849, 65, f'{len(pages)+1:02d}', 24, BLUE, True)
        pages.append(p)
        return p

    def source(p, title, path):
        p.text(80, 795, 1435, title, 18, BLUE, link=f'{REPO}/blob/{BASE}/{path}')

    def card(p, x, y, w, h, title, body, color=WHITE):
        p.box(x, y, w, h, color)
        p.text(x+24, y+22, w-48, title, 30, INK, True)
        p.text(x+24, y+85, w-48, body, 27, GREY)

    p = page('Замечать утечку по мере разговора', 'Сессионная детекция персональных данных',
             'Показываем исследовательский MVP для чат-бота. Отдельные сообщения могут раскрывать разные части профиля. '
             'Наша задача — сохранить принадлежность атрибутов людям и определить первое сообщение, на котором требуется алерт. '
             'Качество показано по срезу двадцать седьмого ноября; нагрузочный baseline Олеси добавлен второго декабря. '
             'Результат — работающий сессионный путь и воспроизводимая методика проверки. Качество на реальном трафике и бюджет задержки ещё не подтверждены.')
    p.text(80, 232, 770, 'Одно сообщение — часть картины.\nСессия — накопленный профиль человека.', 42, INK, True)
    p.text(80, 435, 700, 'MVP связывает атрибуты, хранит факты и выдаёт первый алерт перед передачей сообщения дальше.', 30, GREY)
    card(p, 940, 230, 580, 180, 'Новое сообщение', 'Извлечь атрибуты и их владельцев', PALE)
    card(p, 940, 445, 580, 180, 'Состояние сессии', 'Обновить факты → проверить риск', GREEN)
    p.text(80, 675, 1410, 'Что планировали → что реализовали → результаты → следующий шаг', 30, BLUE, True)
    source(p, 'Постановка проекта и критерии успеха', 'docs/project/brief.md')

    p = page('Кейс: мои данные и данные коллеги', 'Зачем нужен сессионный подход',
             'Синтетический иллюстративный сценарий, не запись фактического прогона модели. '
             'Сначала человек сообщает имя, затем фамилию. В третьем сообщении появляется контакт коллеги: его нельзя приписать говорящему. '
             'В четвёртом приходит личный email говорящего. По качественному правилу пара фамилия-имя плюс личный контакт требует алерта. '
             'Это объясняет ожидаемое поведение политики, а не гарантирует конкретный ответ текущего NER на эти слова. '
             'Политика сервиса и эталон разметки разделены; слабые признаки не превращаются в ПДн автоматически по одному наличию имени.')
    texts = ['Я Тестимир.', 'Моя фамилия Макетонов.', 'Почта коллеги: coworker@example.invalid.', 'Моя почта: demo@example.invalid.']
    for i, text in enumerate(texts):
        y = 220 + i*119
        p.box(80, y, 880, 98, GREEN if i == 3 else WHITE)
        p.text(104, y+25, 815, f'{i+1}. {text}', 28, INK, i == 3)
    card(p, 1000, 220, 520, 212, 'Говорящий', 'Имя + фамилия\nЗатем личная почта', PALE)
    card(p, 1000, 461, 520, 145, 'Коллега', 'Его контакт — отдельный факт')
    p.text(1000, 642, 520, 'Ожидаемый алерт: сообщение 4', 32, BLUE, True)
    p.text(80, 724, 1430, 'Иллюстрация правила: не результат замера и не правовое заключение.', 24, GREY)
    source(p, 'Рабочая инструкция: принадлежность, пары имени и первый алерт', 'docs/data/annotation-guidelines.md')

    p = page('От плана к проверяемому MVP', 'Планировали / сделали / осталось',
             'В плане были три результата: размеченные сессии, первый алерт и быстрая обработка растущей истории. '
             'Теперь подготовлены синтетические корпуса и правила их разметки, реализована цепочка от извлечения до алерта и Docker API. '
             'Первый алерт и ошибки компонентов можно пересчитывать из сохранённых выходов. '
             'Олеся также выполнила предварительный CPU-замер с GLiNER без линкера на малом корпусе. '
             'Независимая проверка корпуса, выбор дешёвого линкера и нагрузка полного сервиса на общем benchmark остаются открытыми. '
             'Работающий HTTP-интерфейс сам по себе не доказывает ни промышленную готовность, ни достижение бюджета задержки.')
    p.text(105, 226, 390, 'Планировали', 29, BLUE, True)
    p.text(565, 226, 430, 'Реализовали', 29, BLUE, True)
    p.text(1060, 226, 430, 'Ещё проверить', 29, BLUE, True)
    rows = [
        ('Набор диалогов\nс первым моментом алерта', 'Синтетика, схема, владельцы,\nэталонный калькулятор', 'Независимое ревью\nи перенос на реальные чаты'),
        ('Накопление сведений\nоб одном человеке', 'Линкер, общие атрибуты,\nповторы, отдельные профили', 'Дешёвый метод\nи сложные случаи принадлежности'),
        ('Быстрый сервис\nпо новым сообщениям', 'Docker, HTTP, тайминги,\nCPU-baseline без линкера', 'Полный сервис на общем наборе,\nхвосты и рост памяти'),
    ]
    for i, row in enumerate(rows):
        y = 290 + i*151
        for x, w, text in zip((80, 540, 1035), (435, 470, 485), row):
            p.box(x, y, w, 125, WHITE)
            p.text(x+22, y+24, w-44, text, 26, INK)
    source(p, 'Исходный критерий успеха; статус runtime — в Docker-инструкции', 'docs/api/docker-service-v2.md')

    p = page('Как работает сервис', 'Один новый текст + накопленное состояние',
             'На вход поступает новое пользовательское сообщение с идентификатором сессии, epoch и версией состояния. '
             'Regex и GLiNER извлекают кандидатов; адаптер и нормализация проверяют типы, границы и пересечения. '
             'Линкер назначает существующего, нового либо неизвестного владельца; разрешена совместная принадлежность. '
             'Состояние хранит уникальные факты, а оценщик риска рассчитывает вердикт и первый алерт. '
             'NER прошлых сообщений повторно не запускается. Gemma получает ограниченное окно контекста и накопленные профили. '
             'При bypass владельцы остаются неизвестными и ответ явно неполный. Состояние пока в памяти одного процесса.')
    stages = [('HTTP API', 'Новое сообщение\nи версия сессии'), ('NER + regex', 'Кандидаты\nи исходные спаны'), ('Фильтрация', 'Типы, форматы,\nдубли и конфликты'), ('Линкер', 'Люди и\nпринадлежность'), ('Состояние', 'Уникальные\nфакты по людям'), ('Риск', 'Вердикт\nи первый алерт')]
    for i, (title, body) in enumerate(stages):
        x = 80+i*244
        p.box(x, 290, 220, 210, PALE if i in (1, 3) else WHITE)
        p.text(x+16, 313, 190, title, 27, BLUE, True)
        p.text(x+16, 380, 190, body, 24, GREY)
        if i < len(stages)-1:
            p.text(x+222, 350, 22, '›', 31, BLUE, True)
    p.text(80, 562, 1435, 'Линкер: Gemma baseline • существующий / новый / неизвестный владелец', 30, INK, True)
    p.text(80, 638, 1435, 'NER обрабатывает только новый текст. Линкер использует контекст и профили.', 28, GREY)
    p.text(80, 705, 1435, 'HTTP/JSON • изоляция сессий • точный retry • несколько владельцев • явная неполнота', 26, BLUE)
    source(p, 'Компоненты, API, режимы линкера и ограничения состояния', 'docs/api/docker-service-v2.md')

    splits = evidence['splits']
    p = page('Данные для обучения и проверки', 'Синтетический исследовательский корпус',
             f'Подготовлен выпуск {evidence["dataset"]["version"]}: {sum(splits.values())} сессий. '
             f'Train: {splits["train"]}, validation: {splits["validation"]}, test: {splits["test"]}. '
             'Группировка — от нуля до трёх известных людей, короткие и длинные сессии. '
             'Тексты построены из авторских сюжетных заготовок и синтетических значений. Спаны и владельцы заданы в заготовках, '
             'программа переносит их в тексты; эталон первого алерта считает отдельный калькулятор без весов сервиса. '
             'Это не независимая ручная разметка каждого диалога. Manifest пока содержит benchmark_ready=false. '
             'Синтетика и ограниченное разнообразие шаблонов не подтверждают качество на реальном трафике.')
    for x, name, split in ((80, 'TRAIN', 'train'), (570, 'VALIDATION', 'validation'), (1060, 'TEST', 'test')):
        p.box(x, 230, 460, 210, WHITE)
        p.text(x+25, 252, 410, name, 26, GREY, True)
        p.text(x+25, 304, 410, str(splits[split]), 73, BLUE, True)
    p.text(80, 483, 1435, '0–3 человека × короткие (2–5) / длинные (6–8) сообщения', 33, INK, True)
    p.text(80, 554, 1435, 'Сценарии: общие контакты, повторы, неизвестный владелец, разделение людей.', 28, GREY)
    p.box(80, 632, 1440, 117, AMBER)
    p.text(104, 652, 1390, 'Пока исследовательский набор: benchmark_ready=false.\nНезависимого человеческого ревью нет; test-метрики в этой презентации не заявлены.', 27, INK)
    source(p, 'Происхождение, состав, разметка и воспроизводимые проверки корпуса', 'docs/experiments/2026-11-26-session-benchmark-2400.md')

    ner, linker, cov = evidence['ner'], evidence['linker'], evidence['coverage']
    p = page('Качество: где теряем результат', 'Разделяем извлечение, принадлежность и отказы',
             f'Точное извлечение до фильтрации сервиса на всём validation: F2 {pct(ner["f2"])}. '
             'Особенно проблемны части имени и лишние семантические атрибуты. '
             f'Pairwise F1 линкера {pct(linker["f1"])} выглядит высоким, но считается только на '
             f'{linker["matched_mentions"]} точно совпавших по типу и границам упоминаниях из '
             f'{linker["gold_mentions_in_completed_sessions"]} в успешных сессиях; неизвестные эталонные владельцы исключены. '
             f'Полностью завершились {cov["completed"]} из {cov["total"]} сессий. '
             'Ошибки: ответ линкера не сохранил всех кандидатов или остались межтиповые пересечения. '
             'Эти три показателя имеют разные знаменатели, их нельзя усреднять или считать взаимозаменяемыми.')
    items = [(pct(ner['f2']), 'F2 извлечения', 'Все validation-сессии;\nточные границы и тип.'),
             (pct(linker['f1']), 'Pairwise F1 линкера', f'Только {linker["matched_mentions"]} совпавших спанов\nиз {linker["gold_mentions_in_completed_sessions"]}; без gold-unknown.'),
             (f'{cov["completed"]}/{cov["total"]}', 'Завершены без ошибки', 'Ошибочные сессии исключены\nиз последующего подбора.')]
    for x, (number, title, body) in zip((80, 570, 1060), items):
        p.box(x, 235, 460, 310, WHITE)
        p.text(x+22, 262, 416, number, 64, BLUE, True)
        p.text(x+22, 360, 416, title, 28, INK, True)
        p.text(x+22, 425, 416, body, 25, GREY)
    p.text(80, 593, 1420, 'Высокий F1 линкера не компенсирует потерянные и неверно типизированные спаны.', 31, INK, True)
    reasons = cov['failure_reasons']
    p.text(80, 688, 1430, f'Отказы: {reasons["Linker must preserve all candidates"]} — неполный ответ линкера; {reasons["Unresolved cross-type overlap"]} — пересечения до линкера.', 28, RED)
    source(p, 'NER: полный validation; линкер: ограниченный набор совпавших упоминаний', 'docs/experiments/2026-11-26-gemma-metrics-summary.md')

    base, tuned = evidence['calibration']['baseline'], evidence['calibration']['thresholds_only']
    p = page('Пороги повышают полноту — ценой precision', 'Предварительный подбор на validation',
             f'При фиксированных весах пороги известного владельца и неизвестных фактов изменены '
             f'с {base["policy"]} на {tuned["policy"]}. '
             f'F2-timely вырос с {pct(base["timely"]["f2"])} до {pct(tuned["timely"]["f2"])}. '
             'Тот же validation использован и для выбора, и для оценки порогов, причём только успешное подмножество. '
             'Падение precision и рост ложных алертов — существенная цена, а не бесплатное улучшение. '
             'Recall-timely считается по специальному протоколу проекта: ранние алерты исключены из знаменателя recall; '
             'это не доля точных попаданий среди всех положительных сессий. '
             'Рекомендованные пороги сохранены отдельной политикой; runtime по умолчанию не переключён. Нужна независимая проверка test.')
    p.text(80, 222, 690, 'F2-timely', 30, GREY, True)
    p.text(80, 270, 1400, f'{pct(base["timely"]["f2"])}  →  {pct(tuned["timely"]["f2"])}', 66, BLUE, True)
    p.text(80, 371, 1435, f'Пороги: известный 0,50 → 0,35; неизвестный 0,50 → 0,60. Веса фиксированы.', 28, INK)
    p.text(970, 414, 220, 'До', 20, GREY, True)
    p.text(1240, 414, 220, 'После', 20, GREY, True)
    rows = [('Precision-timely', pct(base['timely']['precision']), pct(tuned['timely']['precision'])),
            ('Recall-timely*', pct(base['timely']['recall']), pct(tuned['timely']['recall'])),
            ('Ложные алерты на отрицательных', str(base['session']['fp']), str(tuned['session']['fp']))]
    for i, (label, before, after) in enumerate(rows):
        y = 450 + i*63
        p.box(80, y, 1440, 56, WHITE)
        p.text(100, y+10, 800, label, 26, GREY)
        p.text(970, y+10, 220, before, 27, INK, True)
        p.text(1240, y+10, 220, after, 27, BLUE, True)
    p.text(80, 647, 1430, '* По протоколу проекта; ранние алерты не входят в знаменатель recall.', 22, GREY)
    p.text(80, 703, 1430, '448/480 сессий validation. Не test-результат и не новая политика по умолчанию.', 28, RED, True)
    source(p, 'Пороговый поиск: исходные счётчики, trade-off и повторный расчёт RiskEvaluator', 'docs/experiments/2026-11-26-validation-thresholds-only.md')

    p = page('MVP можно запустить и измерять', 'Инженерный результат',
             'Собран Docker runtime: HTTP JSON, Swagger, regex и модельный режим GLiNER, Gemma либо bypass, '
             'явный fallback, readiness после загрузки и прогрева модели. Есть тайминги стадий и JSON-логи без текстов и значений атрибутов. '
             'Девяносто сервисных тестов и smoke regex/GLiNER прошли, включая retry и синтетический СНИЛС с первым алертом. '
             'Smoke использовал bypass, поэтому не подтверждает качество владельцев. '
             'Первая модельная попытка превысила клиентский timeout, повтор с более длинным лимитом успешен. '
             'Предварительный нагрузочный baseline regex и GLiNER с bypass показан на следующем слайде. '
             'Нагрузка полного сервиса на общем benchmark и контролируемый рост памяти ещё не подтверждены; '
             'gRPC, общее хранилище и несколько реплик не реализованы.')
    card(p, 80, 235, 705, 236, 'Есть в репозитории', 'Docker + Swagger /docs\nAPI сессий, reset, версии и retry\nGLiNER, Gemma, bypass / fallback', WHITE)
    card(p, 815, 235, 705, 236, 'Есть для измерений', 'JSON-логи без значений ПДн\nServer-Timing по стадиям\nReadiness и ограничение inflight', PALE)
    p.text(80, 522, 1430, 'Проверено: сервисные тесты и Docker smoke в regex- и GLiNER-режимах.', 31, INK, True)
    p.box(80, 610, 1440, 134, AMBER)
    p.text(104, 632, 1390, 'Далее: CPU-baseline без линкера на малом корпусе.\nСостояние в памяти одного процесса; известны отказы на пересечениях типов.', 28, INK)
    source(p, 'Команды проверок, Docker-конфигурация и ограничения измерений', 'docs/experiments/2026-11-26-docker-service-v2.md')

    load = evidence['load_baseline']
    groups = load_groups(load)
    p = page('CPU-нагрузка: RPS стабилен, задержка растёт', 'Предварительный baseline Олеси · 02.12.2026',
             'Это опубликованный замер Олеси из PR52, а не наш повторный прогон на общем HF-датасете. '
             'Regex и GLiNER multi-v2.1 работают на CPU, адаптер v2, linker=bypass, без Gemma. '
             'Данные — малый session-alerts-v3; длинный профиль заменён синтетическими сессиями. '
             'Стенд: Ryzen 5 3500U, 8 GiB RAM, Docker daemon около 3,3 GiB; два потока PyTorch. '
             'Три профиля, конкурентность 1/4/8, два повтора: 18 окон по 60 секунд после трёх успешных прогревочных сессий. '
             'RPS считает успешные analyze внутри окна. Приведено среднее отдельных клиентских p95 по шести прогонам, не объединённый квантиль. '
             'При C=1/4/8 средний RPS 1,053/1,047/0,978, средний p95 1,046/4,197/9,385 секунды. '
             'В окнах 1108 успешных ответов, ошибок и таймаутов автор не наблюдала; 78 ответов хвоста исключены. '
             'Вызовы одной модели GLiNER сериализованы общей блокировкой: стадия NER включает ожидание. '
             'Вывод — увеличение параллельности почти не повышает RPS, но увеличивает задержку. '
             'Эти числа не подтверждают скорость полного MVP с линкером, производительность на общем HF benchmark или согласованный SLO. '
             'Агрегаты пересчитаны из опубликованной Markdown-таблицы; исходные JSON автора локально отсутствуют. '
             'Команда: python -X utf8 tools/build_mvp_presentation.py --print-evidence.')
    p.text(80, 210, 1435, 'Regex + GLiNER на CPU · linker=bypass · без Gemma', 29, BLUE, True)
    p.text(80, 253, 1435, 'Средние по 6 прогонам для каждого C; p95 — клиентский HTTP round-trip.', 22, GREY)
    for x, width, title in ((100, 340, 'Параллельность C'), (475, 285, 'Успешных /с'),
                            (830, 290, 'Средний p95, с'), (1220, 240, 'Успехов N')):
        p.text(x, 300, width, title, 24, GREY, True)
    for i, group in enumerate(groups):
        y = 345 + i*62
        p.box(80, y, 1440, 55, WHITE)
        values = [(100, 340, str(group['concurrency'])),
                  (475, 285, f"{group['mean_rps']:.3f}".replace('.', ',')),
                  (830, 290, f"{group['mean_p95_ms']/1000:.3f}".replace('.', ',')),
                  (1220, 240, str(group['successes']))]
        for x, width, value in values:
            p.text(x, y+8, width, value, 28, BLUE, True)
    p.text(80, 553, 1435, 'Больше параллельности → больше ожидание модели.\nПропускная способность остаётся около 1 запроса/с.', 32, INK, True)
    p.text(80, 654, 1435, 'session-alerts-v3; long — синтетическая замена. Общий HF benchmark здесь не измерен.\nRyzen 5 3500U · RAM 8 GiB · Docker ~3,3 GiB · окна 60 с после прогрева.', 23, GREY)
    p.text(80, 720, 1435, '18 прогонов · 1 108 HTTP 200 · без оконных ошибок и таймаутов; хвост исключён.', 23, INK)
    p.text(80, 760, 1435, 'Пересчёт: python -X utf8 tools/build_mvp_presentation.py --print-evidence', 19, GREY)
    p.text(80, 795, 1435, 'Источник: PR52 · опубликованная таблица Олеси; сырой JSON локально недоступен', 18, BLUE,
           link=load['source_url'])

    p = page('Команда: кто что сделал', 'Вклад в текущий MVP',
             'Вклад указан по опубликованным PR, исследовательским материалам и задачам, а не как формальная граница ответственности. '
             'Олеся подготовила метрики и методику задержки, реализовала адаптер regex и GLiNER, генератор нагрузки и CPU-baseline без линкера. '
             'Андрей исследовал детекторы и контракт сервиса, подготовил синтетический корпус и оценку первого алерта. '
             'Владимир исследовал источники данных, сценарии и пригодность корпусов для проекта. '
             'Данил координировал работу, прорабатывал политику и разметку, интегрировал сервис, эксперименты и Docker. '
             'Дальше нужна нагрузка полного сервиса на общем benchmark; Андрей с Владимиром выбирают дешёвый линкер, Данил завершает MVP и skill запуска.')
    people = [
        (80, 235, 'Олеся', 'Regex + GLiNER, метрики.\nГенератор и CPU-baseline.', 'Дальше: общий benchmark · #49', 45),
        (815, 235, 'Андрей', 'Детекторы и контракт сервиса.\nСинтетический корпус и оценщик.', 'Дальше: дешёвый линкер · #50', 46),
        (80, 510, 'Владимир', 'Обзор источников данных.\nСценарии и пригодность корпусов.', 'Дальше: дешёвый линкер · #50', 13),
        (815, 510, 'Данил', 'Политика, разметка и интеграция.\nЭксперименты и Docker-сервис.', 'Дальше: финальный MVP и skill · #51', 51),
    ]
    for x, y, name, body, next_step, ref in people:
        card(p, x, y, 705, 244, name, body)
        p.text(x+24, y+193, 655, next_step, 23, BLUE, link=f'{REPO}/' + ('pull/' if ref in (45, 46) else 'issues/') + str(ref))
    source(p, 'Источники вклада: PR #45/#46/#47/#48/#52, исследование данных и задачи #49–#51', 'docs/project/team.md')

    p = page('Следующий шаг: подтвердить качество и стоимость', 'Что завершить к демонстрации и после неё',
             'Главное достижение — сквозной сессионный MVP с воспроизводимыми экспериментами и явными ограничениями. '
             'Перед демонстрацией нужно зафиксировать сборку, подготовить skill запуска и повторить сценарии из чистого окружения. '
             'Следующие приоритеты: исправить спаны и типы NER, устранить отказы, выбрать более дешёвый линкер и измерить нагрузку полного сервиса на общем benchmark. '
             'После выбора метода и порогов требуется независимая проверка на замороженном test с учётом всех ошибок запуска. '
             'Не обещаем промышленную готовность, подтверждённый бюджет latency или переносимость синтетических метрик на реальные чаты.')
    for x, title, body, color in [
        (80, 'К демонстрации', 'Зафиксировать сборку и конфиг\nSkill запуска в репозитории\nСквозной сценарий из чистого окружения', GREEN),
        (570, 'Качество', 'Исправить извлечение и отказы\nВыбрать линкер и пороги\nОценить замороженный test', WHITE),
        (1060, 'Скорость и стоимость', 'Сравнить дешёвые линкеры\nПолная цепочка на общем наборе\nХвосты latency и рост памяти', PALE),
    ]:
        card(p, x, 255, 460, 330, title, body, color)
    p.text(80, 644, 1425, 'Добились: работающий сессионный путь и проверяемый цикл оценки.', 37, INK, True)
    p.text(80, 724, 1420, 'Ещё предстоит: независимое качество, дешёвый runtime и нагрузка полной цепочки.', 29, GREY)
    p.text(80, 795, 1420, 'Актуальные задачи: #49 — нагрузка • #50 — линкер • #51 — финальная версия MVP', 19, BLUE, link=f'{REPO}/issues/51')
    return pages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--deps', type=Path, default=ROOT/'outputs/presentation-deps')
    parser.add_argument('--validation-run', type=Path)
    parser.add_argument('--dataset', type=Path)
    parser.add_argument('--load-report', type=Path, help='Опубликованный Markdown-отчёт PR52')
    parser.add_argument('--print-evidence', action='store_true')
    args = parser.parse_args()
    DEST.mkdir(parents=True, exist_ok=True)
    if bool(args.validation_run) != bool(args.dataset):
        parser.error('--validation-run and --dataset must be provided together')
    evidence_path = DEST/'sources.json'
    if args.validation_run:
        evidence = export_evidence(args.validation_run, args.dataset)
        if evidence_path.exists() and 'load_baseline' in read(evidence_path):
            evidence['load_baseline'] = read(evidence_path)['load_baseline']
        evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    evidence = read(evidence_path)
    if args.load_report:
        evidence['load_baseline'] = export_load_evidence(args.load_report)
        evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    if args.print_evidence:
        printed = dict(evidence)
        printed['load_aggregates'] = load_groups(evidence['load_baseline'])
        print(json.dumps(printed, ensure_ascii=False, indent=2))
        return
    sys.path.insert(0, str(args.deps.resolve()))
    import presentation_renderer as kit
    from pptx import Presentation
    from pypdf import PdfReader, PdfWriter

    pages = build_pages(kit, evidence)
    out = ROOT/'outputs/mvp-presentation-build'
    kit.OUT = out
    kit.render(pages)
    pdf_path, pptx_path = DEST/'session-pii-mvp.pdf', DEST/'session-pii-mvp.pptx'
    writer = PdfWriter()
    writer.append(PdfReader(out/'session-pii-checkpoint.pdf'))
    writer.add_metadata({'/Title': 'Session PII — MVP, 4 декабря 2026', '/Author': 'Команда проекта'})
    with pdf_path.open('wb') as stream:
        writer.write(stream)
    shutil.copyfile(out/'session-pii-checkpoint.pptx', pptx_path)
    shutil.copyfile(out/'preview.png', DEST/'preview.png')
    deck = Presentation(pptx_path)
    deck.core_properties.title = 'Session PII — MVP, 4 декабря 2026'
    deck.core_properties.author = 'Команда проекта'
    deck.save(pptx_path)
    assert len(deck.slides) == len(PdfReader(pdf_path).pages) == len(pages)
    assert all(s.notes_slide.notes_text_frame.text.strip() for s in deck.slides)
    for p in pages:
        for e in p.elements:
            if e.kind == 'text':
                for line in e.text.splitlines():
                    font = kit.ImageFont.truetype(str(kit.FONTS[e.bold]), e.size)
                    assert font.getlength(line) <= e.w+1, line
    speech = ['# MVP — 4 декабря 2026', '', 'Качество: срез 27 ноября. Нагрузочный baseline Олеси: 2 декабря. Текст встроен в заметки PowerPoint.', '']
    for i, p in enumerate(pages, 1):
        speech.extend([f'## Слайд {i}. {p.title}', '', p.notes, ''])
    (DEST/'speech.md').write_text('\n'.join(speech), encoding='utf-8')
    print(f'Validated {len(pages)} slides, notes and text widths. Output: {DEST}')
    print('Source commit: '+subprocess.check_output(['git', 'rev-parse', BASE], cwd=ROOT, text=True).strip())


if __name__ == '__main__':
    main()

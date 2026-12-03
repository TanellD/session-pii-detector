"""Новая версия MVP: план, сделанное, исследования, эксперименты и следующие шаги."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'deliverables/03-mvp-2026-12-04-v2'
OLD = ROOT / 'deliverables/03-mvp-2026-12-04'
REPO = 'https://github.com/TanellD/session-pii-detector'
GIGA_COMMIT = 'f395d16bfe51c6312c55acc8f5eef2734ad163b3'
MAIN_COMMIT = '1974e02'
GIGA_URL = f'{REPO}/blob/{GIGA_COMMIT}/docs/experiments/2026-12-03-gigachat-array-v3-full.md'
RULES_URL = f'{REPO}/blob/{MAIN_COMMIT}/docs/experiments/2026-12-02-common-linker-summary.md'
COMMAND = 'python -X utf8 tools/build_mvp_v2_presentation.py --print-evidence'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


def export_evidence(args):
    giga = read(args.gigachat_report)
    rules = read(args.rules_report)
    old = read(OLD / 'sources.json')
    common = giga['historical_gemma_comparison']
    if common['common_sessions'] != rules['common_completed']:
        raise ValueError('Different common test sizes')
    # Проверяем те же ID, а не только равенство размеров когорт.
    gemma_ids = {p.stem for p in (args.historical_run / 'cached_gemma/predictions').glob('*.json')}
    rule_predictions = {p.stem:read(p) for p in (args.historical_run / 'context_rules/predictions').glob('*.json')}
    giga_predictions = {p.stem for p in (args.gigachat_report.parent / 'test/predictions').glob('*.json')}
    if not gemma_ids <= giga_predictions or not gemma_ids <= set(rule_predictions):
        raise ValueError('Common test IDs differ')
    if len(gemma_ids) != common['common_sessions']:
        raise ValueError('Unexpected historical success cohort')
    # Тот же type-aware scorer, что использован в отчётах; без инференса/API.
    sys.path.insert(0, str(ROOT / '../pr53-gigachat-results/tools'))
    from evaluate_gemma_linker import matched_linker_metrics
    snapshot = read(args.historical_run / 'input-snapshot.json')['records']
    selected = [r for r in snapshot if r['session_id'] in gemma_ids]
    rule_pairwise = matched_linker_metrics([r['gold'] for r in selected],
        [rule_predictions[r['session_id']] for r in selected])
    models = {}
    rule = rules['methods']['context_rules']
    models['rules'] = dict(label='Правила', pairwise=rule_pairwise['f1'],
        timely=rule['test_common']['timely']['f2'], completed=rule['completed'], total=rules['test_sessions'])
    for name, label in [('gigachat', 'GigaChat'), ('gemma', 'Gemma 31B')]:
        result = common['methods'][name]
        alert = result['calibrated_alerts']
        models[name] = dict(label=label, pairwise=result['pairwise']['f1'], timely=alert['timely']['f2'],
            completed=common[name+'_completed'], total=rules['test_sessions'],
            outcomes=dict(exact=sum(x==0 for x in alert['offsets']), early=sum(x<0 for x in alert['offsets']),
                late=sum(x>0 for x in alert['offsets']), missed=alert['session']['fn'], negative_alerts=alert['session']['fp']))
    splits = {}
    for name, value in giga['splits'].items():
        m = value['metrics']
        splits[name] = dict(total=m['total'], completed=m['completed'], failed=m['failed'],
            errors=value['errors'], schema=value['schema_audit'], pairwise=m['linker']['f1'],
            timing=m['timing'], performance=m['performance'])
    files = [args.gigachat_report, args.rules_report, args.historical_run/'input-snapshot.json', OLD/'sources.json']
    return dict(version=2, date='2026-12-03', presentation_date='2026-12-04',
        dataset=dict(old['dataset'], splits=old['splits']), common_sessions=len(gemma_ids), models=models,
        gigachat=splits, calibration=dict(gigachat=giga['calibration']['frozen_selection']['policy'],
            gemma=rules['methods']['cached_gemma']['policy'], rules=rule['policy'],
            gigachat_validation=common['gigachat_validation_sessions'], gemma_validation=common['gemma_validation_sessions']),
        load_baseline=old['load_baseline'],
        sources=[dict(path=str(p.resolve()), sha256=sha(p)) for p in files],
        urls=dict(gigachat=GIGA_URL, rules=RULES_URL,
            caila=f'{REPO}/blob/89fb5bd1a63cf5e4c30d83c6c97c71eb27f62c84/docs/experiments/2026-12-01-caila-long-benchmark-results.md',
            dataset='https://huggingface.co/datasets/tanellD/session-pii-dataset'),
        limitations=['Synthetic templates; no independent human review',
            'Test previously inspected; conditional successful-session metrics',
            'Pairwise on exact matched NER mentions, gold unknown excluded',
            'Separately calibrated policies; validation success cohorts differ',
            'CPU bypass load and GPU linker throughput are not comparable end-to-end measurements'])


def pct(value):
    return f'{value*100:.2f}%'.replace('.', ',')


def number(value, digits=2):
    return f'{value:.{digits}f}'.replace('.', ',')


def build_pages(kit, e):
    pages = []
    BLUE, INK, GREY, WHITE = kit.BLUE, kit.INK, kit.GREY, kit.WHITE
    PALE, GREEN, AMBER = 'E8EDFF', 'E4F1EB', 'FFF0D8'

    def page(title, label, notes):
        p = kit.Page(title, notes + '\nПроверка агрегатов: ' + COMMAND)
        pages.append(p)
        p.text(80, 40, 1435, label.upper(), 21, GREY, True)
        p.text(80, 96, 1440, title, 47, INK, True)
        p.box(80, 180, 95, 5, BLUE)
        p.box(80, 833, 1440, 2, kit.BORDER)
        p.text(80, 853, 1340, 'SESSION PII  /  MVP 04.12.2026  /  ВЕРСИЯ 2 · РЕЗУЛЬТАТЫ НА 03.12', 18, GREY)
        p.text(1455, 849, 65, f'{len(pages):02d}', 24, BLUE, True)
        return p

    def card(p, x, y, w, h, title, body, color=WHITE, size=27):
        p.box(x, y, w, h, color)
        p.text(x+24, y+22, w-48, title, 29 if w<300 else 30, INK, True)
        p.text(x+24, y+83, w-48, body, size, GREY)

    def source(p, label, url=GIGA_URL):
        p.text(80, 795, 1430, label, 18, BLUE, link=url)

    p = page('От плана к проверяемому MVP', 'Сессионная детекция персональных данных',
        'Показываем, что планировали, что реализовали и какие выводы получили из исследований и экспериментов. '
        'MVP анализирует новое сообщение, связывает атрибуты с людьми и определяет первое сообщение, требующее алерта. '
        'Новая версия включает результаты до третьего декабря. Это исследовательский MVP: синтетические данные '
        'и текущие замеры не подтверждают готовность к реальному трафику.')
    p.text(80, 235, 790, 'От отдельных сообщений —\nк профилю человека\nи первому алерту.', 48, INK, True)
    p.text(80, 485, 760, 'Результат этапа: работающий сервис\nи воспроизводимые сравнения методов.', 31, GREY)
    card(p, 950, 230, 570, 190, 'Запланировали', 'Сессионную обработку и методику оценки', PALE)
    card(p, 950, 455, 570, 190, 'Получили', 'MVP, данные, эксперименты и ограничения', GREEN)
    p.text(80, 705, 1400, 'План → сделанное → исследования → эксперименты → выводы и планы', 29, BLUE, True)
    source(p, 'Постановка задачи и критерии успеха', f'{REPO}/blob/{MAIN_COMMIT}/docs/project/brief.md')

    p = page('Что запланировали', 'Три критерия исходной задачи',
        'Исходный план задаёт три критерия: подготовить размеченные сессии, определять момент первого алерта '
        'и обрабатывать новое сообщение без повторного NER всей истории. Для первого критерия подготовлен синтетический '
        'корпус. Для второго реализован оценщик и выполнены сравнения. Для третьего есть функциональная реализация '
        'и отдельные замеры компонентов; бюджет полной цепочки ещё не подтверждён.')
    rows = [('Данные', 'Диалоги, атрибуты, владельцы\nи эталон первого алерта', 'Подготовлено · нужна независимая проверка'),
            ('Качество', 'Находить первое сообщение,\nкоторое требует алерта', 'Реализовано и измерено на синтетике'),
            ('Скорость', 'Обрабатывать новое сообщение\nбез NER всей истории', 'Реализовано · полная нагрузка впереди')]
    for i, (title, body, status) in enumerate(rows):
        y = 225+i*165
        p.box(80, y, 1440, 143, WHITE)
        p.text(104, y+25, 270, title, 34, BLUE, True)
        p.text(390, y+24, 570, body, 28, INK)
        p.text(1010, y+26, 480, status, 26, GREY)
    source(p, 'Критерии: данные → первый алерт → обработка растущей сессии', f'{REPO}/blob/{MAIN_COMMIT}/docs/project/brief.md')

    p = page('Что сделали: сквозной сервис', 'Реализованный путь обработки',
        'Собраны regex и GLiNER, нормализация, назначение владельцев, состояние сессии и политика риска. '
        'Новое сообщение обрабатывается один раз; NER прошлой истории не повторяется. '
        'Поддержаны новые, известные и неизвестные владельцы, а также совместная принадлежность. '
        'Есть API, Docker и наблюдаемость. Состояние пока хранится в памяти одного процесса; '
        'независимая проверка полного развёртывания и нагрузка остаются задачами.')
    p.text(80, 225, 1425, 'Новое сообщение + session_id → обновлённые факты → первый алерт', 31, BLUE, True)
    stages = [('Извлечение', 'Regex + GLiNER\nТип и границы'), ('Нормализация', 'Единый формат\nКонфликты и повторы'),
              ('Линкер', 'Кому принадлежит\nкаждый атрибут'), ('Состояние', 'Уникальные факты\nпо владельцам'), ('Риск', 'Правила + веса\nПервый алерт')]
    for i,(title,body) in enumerate(stages):
        x=80+i*294
        card(p,x,320,264,230,title,body,PALE if i==2 else WHITE,size=24)
        if i<4:
            p.text(x+271,400,23,'›',33,BLUE,True)
    p.text(80, 605, 1400, 'API + Docker · версии состояния · reset · логи и тайминги стадий', 31, INK, True)
    p.text(80, 681, 1400, 'Совместный атрибут может принадлежать нескольким людям.\nНеизвестный владелец сохраняется явно.', 27, GREY)
    source(p, 'Реализация API и ограничения состояния', f'{REPO}/blob/{MAIN_COMMIT}/docs/api/service-scaffold.md')

    d=e['dataset']['splits']
    p = page('Что подготовили: данные и оценку', 'Синтетический session-benchmark-2400-v5',
        'Подготовлен и опубликован синтетический корпус: 2400 сессий, train 1440, validation 480, test 480. '
        'Он содержит тексты, спаны, владельцев и эталон первого алерта. Спаны и владельцы заданы авторскими '
        'сюжетными шаблонами; эталон алерта считает отдельный калькулятор без весов сервиса. '
        'Это не независимая ручная разметка каждого диалога. Подготовлены пакет benchmark, manifest '
        'и сохранённые выходы NER для сопоставимого сравнения линкеров.')
    p.text(80,225,1410,f"{sum(d.values()):,}".replace(',',' ')+' синтетических сессий',43,INK,True)
    for x,label,key in [(80,'Train','train'),(570,'Validation','validation'),(1060,'Test','test')]:
        card(p,x,330,460,190,label,str(d[key]),PALE if key=='validation' else WHITE,size=46)
    p.text(80,565,1400,'Размечено: спаны → владельцы → эталон первого алерта',31,INK,True)
    p.box(80,638,1440,115,AMBER)
    p.text(104,658,1390,'Ограничение: шаблонная синтетика, без независимого ревью.\nПереносимость на реальные диалоги ещё не подтверждена.',27,INK)
    source(p,'Датасет на Hugging Face · версия и условия выпуска',e['urls']['dataset'])

    p=page('Какие исследования провели','От выбора компонентов к правилам работы',
        'Исследования охватывали извлечение, принадлежность, риск и выбор модели. '
        'Олеся исследовала адаптеры и нагрузку; Андрей — детекторы, накопление и правила; '
        'Владимир — источники данных и модели линкеров; интеграция связала эти направления в общий эксперимент. '
        'Распределение показывает основные вклады, а не исключительное авторство каждого компонента. '
        'Прогоны Caila включали Muse Glimmer, GPT-OSS, Gemma, GigaChat и Qwen; Runpod-проверка '
        'GigaChat с сохранённой Gemma 31B является отдельным этапом.')
    items=[(80,225,'Извлечение','Regex + NER и единый контракт.\nСпаны, типы и пересечения.\nОлеся · Андрей',WHITE),
           (815,225,'Принадлежность','Разные люди и общие атрибуты.\nКонтекст, повторы, unknown.\nАндрей · интеграция',PALE),
           (80,500,'Политика риска','Накопление и обязательные правила.\nВеса классов и пороги алерта.\nАндрей · Данил',GREEN),
           (815,500,'Модели и данные','Источники корпусов, пять моделей Caila.\nЗатем GigaChat и Gemma 31B.\nВладимир · интеграция',WHITE)]
    for x,y,title,body,color in items:
        card(p,x,y,705,235,title,body,color,size=26)
    source(p,'Исследования и результаты: PR53 · сравнение моделей; PR54 · накопление',f'{REPO}/pull/53')

    p=page('Какие эксперименты провели','Вопрос → проверка → полученный вывод',
        'Проверяли влияние владельцев на риск, калибровку, формат ответа модели и производительность. '
        'Правила и Gemma сравнивались на одинаковых данных с собственными настройками риска. '
        'Для GigaChat сначала сравнили варианты схемы на части validation, затем зафиксировали array-v3 '
        'и прогнали полный validation и test. Веса и пороги выбраны до test. '
        'Нагрузку regex и GLiNER без линкера и скорость запросов GigaChat оценивали отдельно.')
    rows=[('Нужен ли сильный линкер?','Правила ↔ Gemma','Алерты могут скрывать ошибки владельцев',RULES_URL),
          ('Как выбирать риск?','Отдельные веса и пороги','Калибровка только по validation',GIGA_URL),
          ('Как убрать отказы JSON?','Варианты схемы GigaChat','Строгий массив сохранил качество',GIGA_URL),
          ('Какова скорость?','CPU без линкера; GPU-линкер','Получены отдельные замеры компонентов',e['load_baseline']['source_url'])]
    for i,(question,experiment,result,url) in enumerate(rows):
        y=235+i*122
        p.box(80,y,1440,106,WHITE if i%2==0 else PALE)
        p.text(104,y+20,420,question,27,INK,True)
        p.text(550,y+20,370,experiment,26,GREY)
        p.text(950,y+20,545,result,26,BLUE,link=url)
    source(p,'Все результаты связаны с отчётами, конфигурациями и командами пересчёта')

    p=page('Что получили: качество и покрытие','Test · отдельная калибровка для каждого метода',
        'Качество в таблице считается на общих 443 успешно обработанных test-сессиях всех трёх методов. '
        'Покрытие показано отдельно по всем 480 сессиям. Pairwise относится только к точно совпавшим '
        'NER-упоминаниям и исключает gold unknown. Веса классов и пороги подбирались отдельно. '
        'У правил и Gemma общая калибровка содержит 448 сессий, у GigaChat — 466. '
        'Высокий F2 правил при нулевом pairwise показывает зависимость алертов от состава корпуса '
        'и обязательных правил. Test уже использовался в исследованиях; это сравнительный результат, '
        'не новая независимая финальная оценка.')
    p.text(80,225,1430,f"Качество — общие {e['common_sessions']} успешные сессии; покрытие — весь test.",29,BLUE,True)
    for x,w,label in [(104,375,'Метод'),(520,240,'Pairwise F1'),(805,240,'F2-timely'),(1110,385,'Успешно / test')]:
        p.text(x,305,w,label,24,GREY,True)
    for i,name in enumerate(['rules','gigachat','gemma']):
        m=e['models'][name]; y=365+i*82
        p.box(80,y,1440,70,PALE if name=='gemma' else WHITE)
        p.text(104,y+12,375,m['label'],32,INK,True)
        p.text(520,y+10,240,pct(m['pairwise']),36,BLUE,True)
        p.text(805,y+10,240,pct(m['timely']),36,BLUE,True)
        p.text(1110,y+14,360,f"{m['completed']} / {m['total']}",31,INK,True)
    p.text(80,645,1425,'Gemma лучше по качеству; правила сильны как baseline алертов.',31,INK,True)
    p.text(80,705,1425,'Pairwise — на найденных NER-упоминаниях. Отказы не считаются TN.\nКалибровочные покрытия различаются; test ранее просматривался.',23,GREY)
    p.text(80,795,690,'PR53: GigaChat ↔ сохранённая Gemma',18,BLUE,link=GIGA_URL)
    p.text(820,795,690,'PR54: правила ↔ Gemma',18,BLUE,link=RULES_URL)

    p=page('Почему Gemma лучше по timely','Важно выбрать правильное первое сообщение',
        'Timely означает совпадение первого алерта с эталонным сообщением. Это не время генерации. '
        'У Gemma 170 точных попаданий против 150 у GigaChat; ранних алертов 1 против 17, '
        'алертов на отрицательных сессиях 28 против 67. Поздних алертов поровну — по 6, '
        'пропусков у Gemma 5 против 9. Результат согласуется с более точным назначением владельцев. '
        'Однако политики риска различаются: чистый причинный вклад линкера отдельно от калибровки '
        'этим сравнением не установлен.')
    for x,w,label in [(104,740,'Исход на общем test'),(910,250,'GigaChat'),(1230,250,'Gemma')]:
        p.text(x,240,w,label,27,GREY,True)
    outcome_rows=[('exact','Точно вовремя'),('early','Слишком рано'),('negative_alerts','Алерт на отрицательной сессии'),('missed','Алерт пропущен')]
    for i,(key,label) in enumerate(outcome_rows):
        y=300+i*78
        p.box(80,y,1440,66,WHITE)
        p.text(104,y+12,740,label,29,INK)
        for x,name in [(930,'gigachat'),(1260,'gemma')]:
            p.text(x,y+8,220,str(e['models'][name]['outcomes'][key]),36,BLUE,True)
    p.text(80,650,1430,'Лучше принадлежность → меньше лишнего накопления риска: рабочее объяснение.',29,INK,True)
    p.text(80,714,1430,'Причинный вклад линкера и политики пока не отделён отдельной абляцией.',25,GREY)
    source(p,'Счётчики timely и интерпретация',f'{REPO}/blob/{GIGA_COMMIT}/docs/insights/2026-12-03-gemma-timely-decomposition.md')

    count=sum(s['schema']['responses'] for s in e['gigachat'].values())
    p=page('Что улучшили: контракт ответа GigaChat','Формат проверяется, принадлежность выбирает модель',
        'После неудачной объектной схемы зафиксирован строгий позиционный массив. '
        'На каждый candidate_id нужна ровно одна запись; допустимые ID и служебность ограничены схемой. '
        'Это не ограничивает атрибут одним владельцем: owners может содержать несколько людей. '
        'На полном validation и test все 2639 ответов валидны; 14 и 13 сессий остановлены нормализацией. '
        'Ошибок контракта, генерации и HTTP не наблюдали. Ноль наблюдавшихся ошибок не является '
        'гарантией отсутствия будущих ошибок; формат сам по себе не гарантирует правильную связь.')
    p.text(80,225,730,'0 ошибок контракта',58,BLUE,True)
    p.text(80,315,730,f'на {count:,} ответах'.replace(',',' '),39,INK,True)
    card(p,870,225,650,245,'Сохранили возможности','Новый или известный владелец\nСовместная принадлежность\nЯвно неизвестный владелец',GREEN,size=27)
    p.box(80,445,730,173,WHITE)
    p.text(104,468,680,'candidate_id: c1\nowners: [person-1, person-2]',27,INK)
    p.text(104,566,680,'Синтетическая иллюстрация общего атрибута',20,GREY)
    p.text(870,525,650,'Проверяем структуру ответа.\nСмысл оцениваем отдельной метрикой.',30,INK,True)
    p.text(80,682,1420,'Оставшиеся остановки: нормализация — её нужно исправлять отдельно.',28,GREY)
    source(p,'Зафиксированный array-v3: конфиг, полный прогон и исходные счётчики')

    load=e['load_baseline']; from build_mvp_presentation import load_groups
    groups=load_groups(load); test=e['gigachat']['test']; timing=test['timing']
    p=page('Что измерили по скорости','Два разных стенда и две разные части системы',
        'Слева опубликованный CPU-baseline Олеси: regex и GLiNER, linker bypass, малый session-alerts-v3 '
        'и синтетическая замена long. Окна по 60 секунд после прогрева; среднее отдельных p95, '
        'не объединённый квантиль. Справа вызовы GigaChat BF16 на A40 во время test: '
        'параллельность 4, отдельного прогрева нет, сервер уже прошёл validation, prefix caching включён. '
        'RPS справа — HTTP-ответы линкера на стенде с сохранённым NER. '
        'Эти числа нельзя складывать или использовать как прямой рейтинг производительности полного сервиса. '
        'Стоимость и скорость Gemma в сопоставимых условиях ещё не измерены.')
    card(p,80,225,705,470,'Олеся · CPU · без линкера','Regex + GLiNER\nRyzen 5 3500U · малый корпус',WHITE,size=26)
    for x,w,label in [(104,235,'Параллельность'),(350,150,'RPS'),(540,210,'Средний p95')]:
        p.text(x,395,w,label,22,GREY,True)
    for i,g in enumerate(groups):
        y=440+i*50
        for x,w,value in [(104,235,f"C={g['concurrency']}"),(350,150,number(g['mean_rps'],3)),
                          (540,210,number(g['mean_p95_ms']/1000)+' с')]:
            p.text(x,y,w,value,27,BLUE,True)
    p.text(104,615,650,'Рост очереди повышает задержку;\nRPS почти не растёт.',26,INK)
    card(p,815,225,705,470,'GigaChat · A40 · линкер','Полный test · сохранённый NER\nBF16 · параллельность 4',PALE,size=26)
    p.text(839,400,650,f"{number(test['performance']['response_rps'])} запроса/с",43,BLUE,True)
    p.text(839,490,650,f"p50  {number(timing['p50_seconds'])} с\np95  {number(timing['p95_seconds'])} с\np99  {number(timing['p99_seconds'])} с",29,INK)
    p.text(80,728,1420,'Полный сервис: нагрузка, память и стоимость ещё требуют отдельного замера.',27,GREY)
    p.text(80,795,690,'CPU: отчёт Олеси в PR52',18,BLUE,link=load['source_url'])
    p.text(820,795,690,'GPU: сохранённые вызовы GigaChat в PR53',18,BLUE,link=GIGA_URL)

    p=page('Какие выводы и решения получили','Реализованное отделяем от предлагаемого выбора',
        'Уже реализованы явные владельцы, совместная принадлежность, отдельный риск и проверяемый контракт. '
        'Для дальнейшего MVP предлагаем сохранить Gemma как ориентир качества и правила как обязательный baseline. '
        'GigaChat остаётся кандидатом для более лёгкой конфигурации; экономия пока не подтверждена '
        'сопоставимым замером стоимости. Более высокий охват успешных сессий не компенсирует автоматически '
        'ложные связи и алерты. Выбор для автоматической блокировки не обоснован. '
        'Это исследовательские рекомендации, а не принятый production ADR или смена default-конфигурации.')
    card(p,80,230,705,410,'Уже реализовано','Профили людей и общие атрибуты\nРаздельная оценка линкера и риска\nКалибровка по validation\nПроверяемый контракт и артефакты',GREEN,size=28)
    card(p,815,230,705,410,'Предлагаем для следующего этапа','Gemma — ориентир качества\nПравила — обязательный baseline\nGigaChat — кандидат для оптимизации\nВыбор по качеству, охвату и стоимости',WHITE,size=28)
    p.box(80,686,1440,74,AMBER)
    p.text(104,705,1390,'Стабильный JSON ≠ правильная связь ≠ обоснованный алерт.',30,INK,True)
    source(p,'Результаты и границы выводов: сравнение зафиксированных интеграций')

    p=page('Что планируем дальше','От функционального MVP к обоснованному выбору',
        'Первый приоритет — качество входных атрибутов и нормализация: ошибки извлечения ограничивают всю систему. '
        'Далее разбирать лишние связи и ранние алерты только на validation, сравнить методы на одинаковом '
        'калибровочном срезе. Затем нагрузка полного сервиса и стоимость в сопоставимых условиях. '
        'Нужна новая независимая выборка с ручной проверкой, поскольку текущий test уже исследовался. '
        'Наконец зафиксировать сборку, конфигурацию и воспроизводимый запуск демонстрации. '
        'На этом этапе получен работающий сессионный путь и проверяемый цикл оценки; '
        'готовность к реальному трафику и промышленный SLO пока не подтверждены.')
    card(p,80,235,460,330,'Качество','NER и нормализация\nЛишние связи и ранние алерты\nОбщая калибровочная выборка',WHITE,size=27)
    card(p,570,235,460,330,'Скорость и стоимость','Нагрузка полного сервиса\nОдинаковый стенд для моделей\nСтоимость обработки сессии',PALE,size=27)
    card(p,1060,235,460,330,'Проверка и демонстрация','Новая независимая выборка\nРучная проверка сложных кейсов\nСборка и запуск из чистой среды',GREEN,size=27)
    p.text(80,620,1430,'Сделали MVP и воспроизводимые эксперименты.',40,INK,True)
    p.text(80,700,1430,'Следующий результат — измеренное качество и стоимость выбранной конфигурации.',28,GREY)
    source(p,'Планы следуют из ошибок и ограничений измерений · задачи #49–#51',f'{REPO}/issues/50')
    return pages


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--deps',type=Path,default=ROOT/'../presentation-deps')
    parser.add_argument('--gigachat-report',type=Path,default=ROOT/'../pr53-gigachat-results/data/experiments/gigachat-array-v3-full-20261203/report.json')
    parser.add_argument('--rules-report',type=Path,default=ROOT/'../../data/experiments/linker-joint-weights-test-verified-2026-12-02/report.json')
    parser.add_argument('--historical-run',type=Path,default=ROOT/'../../data/experiments/linker-calibrated-heldout-final-2026-12-01')
    parser.add_argument('--refresh-evidence',action='store_true')
    parser.add_argument('--print-evidence',action='store_true')
    args=parser.parse_args()
    DEST.mkdir(parents=True,exist_ok=True)
    preserved={p.name:sha(p) for p in OLD.iterdir() if p.is_file()}
    evidence_path=DEST/'sources.json'
    if args.refresh_evidence or not evidence_path.exists():
        write(evidence_path,export_evidence(args))
    evidence=read(evidence_path)
    if args.print_evidence:
        print(json.dumps(evidence,ensure_ascii=False,indent=2))
        return
    sys.path.insert(0,str(args.deps.resolve()))
    sys.path.insert(0,str(ROOT/'tools'))
    import presentation_renderer as kit
    from pptx import Presentation
    from pypdf import PdfReader, PdfWriter
    pages=build_pages(kit,evidence)
    kit.OUT=ROOT/'outputs/mvp-v2-build'
    kit.render(pages)
    pdf=PdfWriter(); pdf.append(PdfReader(kit.OUT/'session-pii-checkpoint.pdf'))
    pdf.add_metadata({'/Title':'Session PII — MVP: план, работа и эксперименты · v2','/Author':'Команда проекта'})
    with (DEST/'session-pii-mvp-v2.pdf').open('wb') as stream:
        pdf.write(stream)
    shutil.copyfile(kit.OUT/'session-pii-checkpoint.pptx',DEST/'session-pii-mvp-v2.pptx')
    shutil.copyfile(kit.OUT/'preview.png',DEST/'preview.png')
    deck=Presentation(DEST/'session-pii-mvp-v2.pptx')
    deck.core_properties.title='Session PII — MVP: план, работа и эксперименты · v2'
    deck.core_properties.author='Команда проекта'
    deck.save(DEST/'session-pii-mvp-v2.pptx')
    assert len(deck.slides)==len(PdfReader(DEST/'session-pii-mvp-v2.pdf').pages)==len(pages)==12
    assert all(s.notes_slide.notes_text_frame.text.strip() for s in deck.slides)
    for p in pages:
        for elem in p.elements:
            if elem.kind=='text':
                font=kit.ImageFont.truetype(str(kit.FONTS[elem.bold]),elem.size)
                assert all(font.getlength(line)<=elem.w+1 for line in elem.text.splitlines()), (p.title, elem.text)
                assert elem.y+elem.h<=900
    assert preserved=={p.name:sha(p) for p in OLD.iterdir() if p.is_file()},'Old presentation changed'
    speech=['# MVP — версия 2, 4 декабря 2026','', 'Структура: план → сделанное → исследования → эксперименты → результаты → планы.','']
    for i,p in enumerate(pages,1):
        speech.extend([f'## Слайд {i}. {p.title}','',p.notes,''])
    (DEST/'speech.md').write_text('\n'.join(speech),encoding='utf-8')
    write(DEST/'verification.json',dict(slides=len(pages),pdf_pages=len(pages),notes=True,text_bounds=True,
        old_version_unchanged=True,old_files_sha256=preserved,
        sources_sha256=sha(evidence_path)))
    print('Validated: 12 slides, PDF pages, notes, text bounds; old version unchanged')
    print(DEST)


if __name__=='__main__':
    main()

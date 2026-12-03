"""Короткая презентация MVP: 11 слайдов и воспроизводимые срезы метрик."""
import argparse
import json
import shutil
import sys
from pathlib import Path

import build_mvp_v2_presentation as v2

ROOT = v2.ROOT
DEST = ROOT / 'deliverables/03-mvp-2026-12-04-v3'
COMMAND = 'python -X utf8 tools/build_mvp_v3_presentation.py --print-evidence'


def export(args):
    e = v2.export_evidence(args)
    sys.path.insert(0, str(ROOT / '../pr53-gigachat-results/tools'))
    from evaluate_random_linker import extraction
    from tune_runtime_risk import replay_actual
    from calibrate_cached_risk import measured
    from session_pii.risk import RiskPolicy
    package = ROOT / '../session-adapter-integration/data/experiments/cheap-linker-benchmark-v1-2026-11-26/validation'
    snapshot = package / 'targets/snapshot.json'
    ner = package / 'inputs/ner.jsonl'
    records = v2.read(snapshot)['records']
    raw = [json.loads(line) for line in ner.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    byid = {r['session_id']: r for r in raw}
    predictions = []
    for r in records:
        pred = []
        assert len(r['gold']['messages']) == len(byid[r['session_id']]['messages'])
        for gold, msg in zip(r['gold']['messages'], byid[r['session_id']]['messages']):
            pred.extend(dict(message_id=gold['id'], **{k:s[k] for k in ('type','start','end')}) for s in msg['spans'])
        predictions.append(pred)
    excluded = {'person','first_name','last_name','patronymic'}
    golds = [r['gold'] for r in records]
    filtered = [dict(g, entities=[a for a in g['entities'] if a['type'] not in excluded]) for g in golds]
    e['ner'] = dict(sessions=len(records), full=extraction(golds,predictions),
        without_names=extraction(filtered,[[a for a in p if a['type'] not in excluded] for p in predictions]),
        excluded=sorted(excluded), split='validation')
    basefile = args.gigachat_report.parent / 'test/baseline-policy.json'
    baseline = v2.read(basefile)
    cached = {p.stem:v2.read(p) for p in (args.historical_run/'cached_gemma/predictions').glob('*.json')}
    rows = [r for r in v2.read(args.historical_run/'input-snapshot.json')['records'] if r['session_id'] in cached]
    expected = [dict(expected=r['expected_first_alert'],uncertain=r['final_uncertain']) for r in rows]
    policies = dict(baseline=baseline, tuned=e['calibration']['gemma'])
    results = {}
    for key, policy in policies.items():
        actual = [replay_actual(r,cached[r['session_id']],RiskPolicy.model_validate(policy)) for r in rows]
        results[key] = measured(expected,actual)
    frozen = v2.read(args.rules_report)['methods']['cached_gemma']['test_common']
    for key in ('session','timely'):
        assert abs(results['tuned'][key]['f2']-frozen[key]['f2']) < 1e-12
    e['service'] = dict(model='Gemma 31B',sessions=len(rows),policies=policies,results=results,
        delta_pp={k:(results['tuned'][k]['f2']-results['baseline'][k]['f2'])*100 for k in ('session','timely')})
    e['sources'].extend(dict(path=str(p.resolve()),sha256=v2.sha(p)) for p in (snapshot,ner,basefile))
    from build_mvp_presentation import load_groups
    e['load_groups'] = load_groups(e['load_baseline'])
    e['version'] = 3
    return e


def pages(kit,e):
    out=[]
    B,I,G,W = kit.BLUE,kit.INK,kit.GREY,kit.WHITE
    def page(title, subtitle, notes):
        p=kit.Page(title,notes+'\n\nЧисла и исходные хеши: '+COMMAND)
        out.append(p)
        p.text(80,55,1440,title,48,I,True)
        p.text(80,135,1440,subtitle,26,G)
        p.text(80,844,1350,'Session PII · MVP · 4 декабря 2026',17,G)
        p.text(1470,844,65,f'{len(out):02}',17,B,True)
        return p
    def box(p,x,y,w,h,title,body,color=W):
        p.box(x,y,w,h,color)
        p.text(x+28,y+24,w-56,title,32,B,True)
        p.text(x+28,y+90,w-56,body,28,I)
    def footer(p,text):
        p.text(80,770,1440,text,21,G)
    p=page('ПДн накапливаются в диалоге','Задача: заметить риск в сессии, даже если сообщения по отдельности безопасны.',
        'Синтетический пример из первого MVP. Эталонный алерт на четвёртом сообщении иллюстрирует правило сочетания имени и личного контакта; это не трасса измеренного ответа модели. MVP: текстовые пользовательские сообщения, заданные классы, память сессии в одном процессе; исследовательская проверка на синтетике.')
    for i,(text,tag) in enumerate([('Я Тестимир.','имя'),('Моя фамилия Макетонов.','фамилия'),('Почта коллеги: coworker@example.invalid.','чужой контакт'),('Моя почта: demo@example.invalid.','алерт')]):
        y=240+i*105
        p.box(80,y,1050,82,W if i<3 else 'E8EDFF')
        p.text(108,y+20,990,f'{i+1}. {text}',28,I)
        p.text(1180,y+20,335,tag,27,B,True)
    footer(p,'Границы MVP: текст · заданные классы · память одной сессии · синтетические данные')

    p=page('Команда','Четыре направления работы — один сессионный сервис.', 'Роли указаны по распределению команды, предоставленному Данилом.')
    box(p,80,230,705,220,'Данил','Границы MVP и финальный сервис\nПрезентация и LLM-разметка')
    box(p,815,230,705,220,'Олеся','Выделение и адаптация сущностей\nНагрузочный профиль и метрики')
    box(p,80,480,705,250,'Вова','Исследование существующих наборов\nСвязывание сущностей')
    box(p,815,480,705,250,'Андрей','Правила и генерация синтетики, линкер\nОбзор методов извлечения\nПрототип контракта сервиса')

    p=page('Что планировали — и сделали','Основные задачи MVP закрыты; первичные замеры получены.',
        'Выполнены функциональный MVP, набор данных, методика и первичные замеры. Изучение условий алерта относится к исследовательским правилам, а не к оценке частоты событий на реальном трафике. Финальная выдерживаемая нагрузка полного сервиса остаётся следующим этапом.')
    tasks=['Определить границы MVP','Условия алерта и правила разметки','Сформировать пул метрик','Собрать датасет','Адаптировать NER под наши классы','Связать атрибуты с персонами','Разработать механизм алертинга','Собрать MVP, измерить качество и скорость']
    for i,t in enumerate(tasks):
        x=80 if i<4 else 815; y=245+(i%4)*115
        p.polygon([(x+4,y+18),(x+10,y+12),(x+20,y+23),(x+39,y+2),(x+46,y+8),(x+20,y+38)],B)
        p.text(x+65,y,640,t,30,I)
    footer(p,'Следующий этап — замер полного сервиса на более мощном стенде.')

    p=page('Как устроен сервис','От сообщения — к атрибутам людей и сессионному алерту.',
        'Схема реализованного пути. GLiNER и regexp дают кандидатов, адаптер нормализует и проверяет формат и контрольные суммы применимых классов. Линкер связывает атрибуты с персонами или оставляет владельца неизвестным; возможны общие владельцы. Риск считается отдельно для каждой персоны и неизвестного владельца. Хранилище сессии сохраняет факты между сообщениями.')
    stages=[('Сообщение','Текст + session_id'),('Извлечение','GLiNER + regexp'),('Адаптер','Нормализация\nи проверки'),('Линкер','Атрибут → персона'),('Риск и алерт','Веса + пороги')]
    for i,(title,body) in enumerate(stages):
        x=80+i*292
        p.box(x,300,270,205,'E8EDFF' if i==4 else W)
        p.text(x+18,325,234,title,28,B,True)
        p.text(x+18,390,234,body,24,I)
        if i<4:
            p.polygon([(x+274,392),(x+287,401),(x+274,410)],B)
    p.box(665,595,560,115,'E4F1EB')
    p.text(693,618,504,'Память сессии: факты и персоны',29,I,True)
    p.box(1090,515,4,70,B)
    p.polygon([(1083,525),(1092,510),(1101,525)],B)
    p.polygon([(1083,577),(1092,592),(1101,577)],B)
    footer(p,'Ответ: обнаруженные сущности, их владельцы, риск и решение об алерте.')

    p=page('Данные: общий набор для сравнения','session-benchmark-2400-v5 · полностью синтетические диалоги',
        'Авторские шаблоны со спанами и владельцами; эталон первого алерта по калькулятору разметки. Разделение train/validation/test зафиксировано. 0–3 персоны, короткие и длинные диалоги, личные, чужие, общие и неизвестные владельцы. Независимое человеческое ревью не проведено, benchmark_ready=false. Нагрузочный набор Олеси отличается от этого датасета.')
    for x,n,label in [(80,'1 440','train'),(570,'480','validation'),(1060,'480','test')]:
        p.text(x,260,460,n,78,B,True); p.text(x,365,460,label,31,I)
    p.text(80,495,1420,'Сущности → владельцы → первый ожидаемый алерт',36,I,True)
    p.text(80,580,1400,'Короткие и длинные диалоги, несколько персон,\nчужие контакты и неизвестный владелец.',31,I)
    footer(p,'Синтетика позволяет сравнивать методы; перенос на реальные диалоги ещё не подтверждён.')
    p.text(80,713,1440,'Датасет на Hugging Face',22,B,link=e['urls']['dataset'])

    n=e['ner']
    p=page('NER: качество зависит от классов имени','GLiNER multi-v2.1 + regexp + проверки формата и контрольных сумм',
        '480 validation-сессий, строгая type-aware оценка точных спанов. Полная оценка TP681 FP895 FN825. Срез исключает из gold и predictions first_name,last_name,patronymic,person: TP530 FP368 FN24. Это диагностический срез, не итоговое качество NER. Общий PERSON сохраняется, если адаптер не уверен в разбиении имени; специфичные части имеют приоритет, повторное начисление риска исключается. Контрольные суммы применяются к ИНН, СНИЛС и банковским картам, не ко всем сущностям. Остаются и другие ошибки, например FP organization.')
    for x,key,label in [(80,'full','F₂ · все классы'),(815,'without_names','F₂ · без частей ФИО и PERSON')]:
        p.box(x,245,705,235,W if x==80 else 'E8EDFF')
        p.text(x+28,270,649,v2.pct(n[key]['micro']['f2']),66,B,True)
        p.text(x+28,385,649,label,29,I)
    p.text(80,545,1430,'Части имени могут остаться общим PERSON.',34,I,True)
    p.text(80,615,1430,'Сервис это поддерживает, строгая метрика по частям ФИО — штрафует.',28,I)
    footer(p,'Validation · 480 сессий · исключённые классы убраны и из эталона, и из предсказаний')

    p=page('Линкер: кто владелец атрибутов?','Pairwise F₁: насколько правильно атрибуты объединены по людям.',
        'Сравнение на одинаковых 443 успешно обработанных test-сессиях. Pairwise считается по точно совпавшим с эталоном NER-упоминаниям; gold unknown исключён. Это условная оценка связей, а не всего извлечения. Правила имеют F1=0 на данном matched-срезе, но способны давать высокое качество алерта; это разные задачи. Звёздочка: успешны правила467/480, Giga467/480, Gemma443/480. Ошибки включают нормализацию и ошибки исторического прогона, не только ответы LLM.')
    for x,key in [(80,'rules'),(570,'gigachat'),(1060,'gemma')]:
        m=e['models'][key]
        p.text(x,270,460,m['label'],34,I,True)
        p.text(x,355,460,v2.pct(m['pairwise']),69,B,True)
        p.text(x,465,460,f"Успешно {m['completed']}/{m['total']}*",27,G)
    p.text(80,620,1410,'Gemma — лучший результат связывания на общем срезе.',35,I,True)
    footer(p,'* Часть сессий завершилась ошибкой. Метрики: только общий успешный test-срез, 443 сессии.')

    s=e['service']; base=s['results']['baseline']; tuned=s['results']['tuned']
    p=page('Сервис: калибровка увеличивает полноту','Gemma · один и тот же test-срез · стандартная и подобранная политика риска',
        'Baseline пересчитан без новых запросов по тем же 443 сохранённым предсказаниям Gemma. Подобраны одновременно веса классов и два порога алерта, только на 448 успешных validation-сессиях. Test для этой калибровки не использовался, но ранее исследовался — это не новый слепой тест. F2-timely по определению репозитория требует алерт вовремя и сильнее штрафует пропуски. Ложные алерты на отрицательных сессиях выросли с18 до28 из261 — цена роста полноты. Метрики не включают37 неуспешных test-сессий.')
    for x,t in [(80,'Метрика'),(650,'Стандартная'),(1010,'Подобранная'),(1340,'Δ, п.п.')]: p.text(x,245,250 if x>600 else 510,t,26,G,True)
    for i,(label,key) in enumerate([('F₂ алерта вовремя','timely'),('F₂ по сессии','session')]):
        y=330+i*115
        p.text(80,y,540,label,33,I,True)
        p.text(650,y,300,v2.pct(base[key]['f2']),38,I)
        p.text(1010,y,300,v2.pct(tuned[key]['f2']),38,B,True)
        p.text(1340,y,180,'+'+v2.number(s['delta_pp'][key]),32,B,True)
    p.text(80,610,1440,'Цена роста полноты: ложные алерты 18 → 28 из 261 отрицательной сессии.',29,I)
    footer(p,'Калибровались веса и пороги вместе · validation: 448 успешных сессий · test: 443')

    bp=s['policies']['baseline']; tp=s['policies']['tuned']
    p=page('Что изменили в политике риска','Gemma · веса классов и пороги подбирались совместно на validation.',
        'Показана политика Gemma, её нельзя автоматически переносить на другой линкер. Полный список весов сохранён в sources.json. Увеличение порогов не означает снижение чувствительности, поскольку одновременно выросли веса ряда классов. Результат предыдущего слайда относится к совокупности изменений, а не только порогам.')
    box(p,80,235,705,225,'Порог персоны','0,50 → 0,85     Δ +0,35')
    box(p,815,235,705,225,'Неизвестный владелец','0,50 → 1,20     Δ +0,70')
    p.text(80,510,1440,'Примеры изменения весов',31,I,True)
    for i,(label,key) in enumerate([('Email','email'),('Адрес','address'),('Фамилия','last_name')]):
        x=80+i*490
        p.text(x,590,455,label,28,G)
        p.text(x,645,455,f"{v2.number(bp['weights'][key])} → {v2.number(tp['weights'][key])}",39,B,True)
    footer(p,'Полные веса обеих конфигураций и результаты воспроизводятся из sources.json.')

    p=page('Нагрузка: профиль собран, первый замер есть','Локальный CPU · regex + GLiNER + адаптер · без линкера',
        'Опубликованная матрица Олеси: short/mixed/long × параллельность1/4/8 ×2 повтора =18 прогонов. Окно60с после3 успешных прогревочных сессий. Ryzen53500U,8GiB RAM, Docker около3.3GiB,2 потока PyTorch. На слайде средние RPS и средние индивидуальных p95 по6 прогонам каждого уровня; это не объединённый p95. Нагрузочные данные session-alerts-v3, длинный профиль заменён синтетикой; это не общий HF test. Опубликовано1108 успешных запросов без ошибок/таймаутов,78 хвостовых исключены. Сырые JSON здесь недоступны, использован опубликованный отчёт. Нельзя трактовать как нагрузку полного сервиса с LLM.')
    for x,t in [(80,'Параллельность'),(650,'Сессий/с'),(1120,'p95, с*')]: p.text(x,245,420,t,29,G,True)
    for i,g in enumerate(e['load_groups']):
        y=325+i*95
        for x,t in [(80,str(g['concurrency'])),(650,v2.number(g['mean_rps'],3)),(1120,v2.number(g['mean_p95_ms']/1000,3))]: p.text(x,y,400,t,40,B,True)
    p.text(80,650,1440,'Больше параллельности → длиннее очередь; пропускная способность почти не растёт.',29,I)
    footer(p,'* Среднее p95 по профилям/повторам. Следующий замер — полный сервис на мощном стенде.')

    p=page('Следующие шаги','От исследовательского MVP — к финальному сравнению и публикации.',
        'Завершить эксперимент с линкером: есть перспективный кандидат, его преимущество ещё предстоит подтвердить на сопоставимых данных, с учётом ошибок и полной стоимости. Оформить результаты и ограничения в статью Habr/Medium. Измерить финальную выдерживаемую нагрузку полного сервиса на более мощном стенде.')
    for i,(title,body) in enumerate([('Завершить эксперимент с линкером','Есть перспективный вариант — проверить качество и устойчивость.'),('Описать результаты в статье','Хабр / Medium: данные, методика, выводы и ограничения.'),('Замерить финальную нагрузку','Полный сервис на более мощной машине.')]):
        y=245+i*170
        p.text(80,y,70,str(i+1),48,B,True)
        p.text(180,y,1320,title,36,I,True)
        p.text(180,y+65,1320,body,28,G)
    return out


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
    preserved={str(p.relative_to(ROOT)):v2.sha(p) for d in (v2.OLD,v2.DEST) for p in d.iterdir() if p.is_file()}
    source=DEST/'sources.json'
    if args.refresh_evidence or not source.exists(): v2.write(source,export(args))
    e=v2.read(source)
    if args.print_evidence:
        print(json.dumps(e,ensure_ascii=False,indent=2)); return
    sys.path.insert(0,str(args.deps.resolve())); sys.path.insert(0,str(ROOT/'tools'))
    import presentation_renderer as kit
    from pptx import Presentation
    from pypdf import PdfReader
    deck=pages(kit,e); kit.OUT=ROOT/'outputs/mvp-v3-build'; kit.render(deck)
    for src,dst in [('session-pii-checkpoint.pdf','session-pii-mvp-v3.pdf'),('session-pii-checkpoint.pptx','session-pii-mvp-v3.pptx'),('preview.png','preview.png')]: shutil.copyfile(kit.OUT/src,DEST/dst)
    ppt=Presentation(DEST/'session-pii-mvp-v3.pptx')
    ppt.core_properties.title='Session PII — MVP · версия 3'; ppt.save(DEST/'session-pii-mvp-v3.pptx')
    assert len(ppt.slides)==len(PdfReader(DEST/'session-pii-mvp-v3.pdf').pages)==len(deck)==11
    assert all(s.notes_slide.notes_text_frame.text.strip() for s in ppt.slides)
    for p in deck:
        texts=[a for a in p.elements if a.kind=='text']
        for a in texts:
            font=kit.ImageFont.truetype(str(kit.FONTS[a.bold]),a.size)
            assert all(font.getlength(line)<=a.w+1 for line in a.text.splitlines()),(p.title,a.text)
        for i,a in enumerate(texts):
            for b in texts[i+1:]:
                assert not (a.x<b.x+b.w and b.x<a.x+a.w and a.y<b.y+b.h and b.y<a.y+a.h),(p.title,a.text,b.text)
    assert preserved=={key:v2.sha(ROOT/key) for key in preserved}
    speech=['# MVP — короткая версия, 11 слайдов','']
    for i,p in enumerate(deck,1): speech.extend([f'## {i}. {p.title}','',p.notes,''])
    (DEST/'speech.md').write_text('\n'.join(speech),encoding='utf-8')
    v2.write(DEST/'verification.json',dict(slides=11,notes=True,text_bounds=True,no_text_overlap=True,previous_versions_unchanged=True,sources_sha256=v2.sha(source)))
    print('Validated: 11 slides, notes, bounds, no text overlap; v1/v2 unchanged')
    print(DEST)


if __name__=='__main__': main()

"""Построение таблиц и графиков для локального черновика статьи."""
import json
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parents[1]
EXP=ROOT/'data/experiments'
DEST=EXP/'final-linker-v2'
ASSETS=ROOT/'docs/project/drafts/habr-assets'
NAMES={'nb':'Наивный Байес','profile':'Профили','zero':'GLiNER zero-shot','named':'GLiNER с именами',
       'head':'Дообученная голова','zero_profile':'GLiNER и профили','head_profile':'Голова и профили',
       'lora':'LoRA','lora_profile':'LoRA и профили','gemma':'Gemma 31B'}
SPLITS={'validation':'Validation','test':'Diverse test','long':'Workshops','free':'Free200'}


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def bundle(spec):
    name=spec['selected']
    cfg=spec['candidates'][name]['config']
    assert name in ('head_profile','lora_profile')
    dst=DEST/'bundle'
    dst.mkdir(exist_ok=True)
    shutil.copyfile(EXP/'russian-v2/profile.json',dst/'profile.json')
    shutil.copyfile(EXP/'gliner-owner-v3/full/head.pt',dst/'head.pt')
    if name=='lora_profile':
        shutil.copyfile(EXP/'owner-lora-v1/adapter.pt',dst/'adapter.pt')
    for file,data in [('risk',cfg['policy']),('linker',dict(cutoff=cfg['cut'],margin=cfg['margin'],lora=name=='lora_profile'))]:
        (dst/(file+'.json')).write_text(json.dumps(data,indent=2),encoding='utf8')


def grid(rows,scope):
    yield '| Метод | N | Pair P | Pair R | Pair F1 | F2 timely | F2 session | FP0 | Рано / поздно | Все у одного | Точное разделение |'
    yield '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|'
    for k,name in NAMES.items():
        d=rows[k][scope]
        a,m,l=d['alerts'],d['multi'],d['link']
        cols=[name,str(d['n'])]+[f'{v:.4f}' for v in [l['precision'],l['recall'],l['f1'],a['timely']['f2'],a['session']['f2']]]
        cols.extend([f"{a['fp0']:.1%} ({a['fp0_numerator']}/{a['fp0_denominator']})",
                     f"{a['offset']['early']}/{a['offset']['late']}",f"{m['collapse']}/{m['eligible']}",
                     f"{m['exact']}/{m['eligible']}"])
        yield '| '+' | '.join(cols)+' |'


def charts(report):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    ASSETS.mkdir(exist_ok=True,parents=True)
    plt.rcParams.update({'font.family':'DejaVu Sans','svg.fonttype':'none','font.size':12})
    keys=['nb','profile','head_profile','lora_profile','gemma']
    colors=['#59677d','#b85d28','#1763a0','#087967','#7853a6']
    for mode in ['timely','owners']:
        fig,axes=plt.subplots(1,3,figsize=(14,5.4))
        fig.subplots_adjust(left=.18,right=.97,bottom=.21,top=.72,wspace=.24)
        y=np.arange(len(keys))
        for i,(s,ax) in enumerate(zip(['test','long','free'],axes)):
            data=[report[s][k]['paired'] for k in keys]
            if mode=='timely':
                values=[d['alerts']['timely']['f2'] for d in data]
                n=data[0]['n']
            else:
                values=[d['multi']['collapse']/d['multi']['eligible'] for d in data]
                n=data[0]['multi']['eligible']
            ax.barh(y,values,height=.57,color=colors,zorder=2)
            ax.set(yticks=y,yticklabels=[NAMES[k] for k in keys] if i==0 else [],xlim=(0,1.13))
            ax.set_xticks([0,.25,.50,.75,1],['0','0,25','0,50','0,75','1'] if mode=='timely' else ['0','25%','50%','75%','100%'])
            ax.tick_params(length=0,pad=8)
            ax.set_title(f'{SPLITS[s]}  ·  n = {n}',loc='left',pad=13,fontsize=14,fontweight='bold')
            ax.grid(axis='x',color='#dee5ea')
            ax.spines[:].set_visible(False)
            ax.invert_yaxis()
            for j,v in enumerate(values):
                label=(f'{v:.3f}' if mode=='timely' else f'{v:.1%}').replace('.',',')
                ax.text(v+.022,j,label,va='center',fontsize=11)
        title='Первый алерт точно в срок' if mode=='timely' else 'Когда линкер приписал всё одному человеку'
        subtitle=('F2-timely на общих успешно обработанных сессиях. Выше — лучше.' if mode=='timely' else
                  'Доля сессий, где NER нашёл атрибуты разных людей, а линкер выдал один ID. Ниже — лучше.')
        fig.text(.035,.92,title,fontsize=21,fontweight='bold',color='#132c45')
        fig.text(.035,.85,subtitle,fontsize=13,color='#42566a')
        fig.text(.035,.045,'Синтетические данные  ·  Параметры выбраны на Diverse validation  ·  Free200 без независимой проверки',color='#42566a',fontsize=11)
        for ext in ('png','svg'):
            fig.savefig(ASSETS/f'v2-{mode}.{ext}',dpi=160)
        plt.close(fig)


def main():
    spec=read(DEST/'selection.json')
    report=read(DEST/'metrics.json')
    bundle(spec)
    lines=['# Выбор линкера для Diverse v2 и проверка переноса','',
           '17 декабря 2026 · исследовательский прогон команды session-pii · без привязки к issue.','',
           'Гипотеза — оценка пар атрибутов вместе с профилями улучшает своевременность относительно одних профилей.','',
           '## Настройка','',
           'session-diverse-3600-v2 (train 2160, validation 720, test 720), session-workshops-192-v2 и free-dialogues-200-v1. '
           'Последние два набора используются только для проверки переноса. Для воспроизведения нужны локальные релизы, '
           'выходы GLiNER NER + regexp, сохранённые оценки пар и ответы Gemma. Расчёт на CPU, без повторного вызова API.',
           'Запуск из корня через `python tools/final_linker_v2.py` и `python tools/publish_linker_v2.py`.',
           'Рантайм оценки 197ba73, базовая ветка 07f0aea с локальными изменениями. Синтетика, тесты ранее просмотрены, независимой проверки нет.',
           'Выбор среди локальных методов с полным покрытием по максимуму F2-timely на validation при FP0 ≤ 20%. Для NB нет допустимого решения, показан вариант без лимита. Gemma оценена на успешных ответах. На тестах параметры зафиксированы.',
           'Спаны совпадают по границам и типу. В столбцах разделения нужны найденные упоминания хотя бы двух разных единственных владельцев. Общие и эталонные неизвестные исключены из этих двух столбцов.','',
           '## Результаты','',
           'По критерию validation выбран вариант «'+NAMES[spec['selected']]+'». '
           'Параметры и веса лежат в `data/experiments/final-linker-v2/bundle`. Сетка и поиск весов описаны в `tools/joint_owner_risk.py`. '
           'Порог неизвестного владельца 0,50 сохранился при поиске. Это не доказывает его оптимальность.','',
           '| Метод | Порог связи | Отрыв | Человек | Неизвестный | Нижняя граница FP0 на сетке |',
           '|---|---:|---:|---:|---:|---:|']
    for name,title in NAMES.items():
        d=spec['candidates'][name]
        c=d['config']
        p=c['policy']
        cut,margin=(c['cut'],c['margin']) if name not in ('profile','nb','gemma') else ('—','—')
        lines.append(f"| {title} | {cut} | {margin} | {p['person_threshold']} | {p['unknown_threshold']} | {d['floor']}/{d['neg']} |")
    for split,title in SPLITS.items():
        rows=report[split]
        ner=rows['nb']['full']['ner']
        lines+=['','## '+title,'',f"NER + regexp, micro. P {ner['precision']:.4f}, R {ner['recall']:.4f}, F2 {ner['f2']:.4f}.",
                '','### На всех доступных сессиях каждого метода','',*grid(rows,'full'),
                '','### На пересечении с Gemma','',*grid(rows,'paired')]
    if (DEST/'bootstrap.json').exists():
        lines+=['','## Устойчивость разницы F2-timely','',
                'Запустить `python tools/check_final_linker_v2.py`, затем `python tools/publish_linker_v2.py`. '
                'Разница в п.п. для обученной головы с профилями за вычетом LoRA с профилями. '
                '95% интервал по 3000 парным перевыборкам сессий, seed 171226. '
                'Параметры зафиксированы. Повторение шаблонов и отбор по validation ограничивают интерпретацию.','',
                '| Срез | Разница, п.п. | Интервал, п.п. |','|---|---:|---:|']
        for split,(low,high) in read(DEST/'bootstrap.json').items():
            head,lora=[report[split][m]['full']['alerts']['timely']['f2'] for m in ('head_profile','lora_profile')]
            lines.append(f'| {SPLITS[split]} | {(head-lora)*100:+.2f} | {low:+.2f} … {high:+.2f} |')
    for path in sorted(DEST.glob('cpu-*.json')):
        bench=read(path)
        lines+=['','## '+path.stem,'',bench['cpu']+' · '+bench['os']+' · '+bench['method'],
                '',f"Пересчёт через `python tools/stress_linker_v2.py --label {path.stem[4:]} --matrix {','.join(bench['runs'])} --threads {bench['threads']}`.",
                '','| Процессы × клиенты | N | Сообщений/с | p50 мс | p95 мс | p99 мс | Максимум мс | CPU ядра | Сумма пиков МиБ | Неполные |',
                '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
        for mode,r in bench['runs'].items():
            a=r['all_ms']
            lines.append(f"| {mode} | {r['requests']} | {r['rps']:.2f} | {a['p50']:.1f} | {a['p95']:.1f} | {a['p99']:.1f} | {a['maximum']:.1f} | {r['cpu_cores']:.2f} | {r['peak_sum_mib']:.0f} | {r['incomplete']} |")
        if path.stem=='cpu-local':
            lines+=['','Локальная Windows-машина. Часть прогона с двумя процессами пересеклась с расчётом интервалов. '
                    'Результат чувствителен к фоновой нагрузке и доступной памяти. Это предварительный замер вне Runpod.']
        if path.stem=='cpu-runpod':
            lines+=['','Runpod cpu3c, 8 vCPU, 16 ГБ, EU-RO-1. Для повтора собрать архив через '
                    '`python tools/pack_stress_linker_v2.py`, развернуть в пустой папке на Ubuntu 24.04 '
                    'с Python 3.12 и выполнить `bash start-cpu.sh`. Скопировать `cpu-runpod.json`, '
                    '`mem.log` и `memory.events` в `data/experiments/final-linker-v2` и выполнить '
                    '`python tools/publish_linker_v2.py`.','',
                    '| Процессы × клиенты | Пик anon, ГБ | Пик с кешем, ГБ | NER p95, мс | Линкер p95 на непустых, мс |',
                    '|---|---:|---:|---:|---:|']
            samples=[list(map(int,s.split())) for s in (DEST/'mem.log').read_text().splitlines()]
            events=dict(s.split() for s in (DEST/'memory.events').read_text().splitlines())
            for i,(mode,r) in enumerate(bench['runs'].items()):
                group=[s for s in samples if s[0]==i]
                anon=max(s[2] for s in group)/1e9
                total=max(s[1] for s in group)/1e9
                lines.append(f"| {mode} | {anon:.2f} | {total:.2f} | {r['ner_ms']['p95']:.1f} | {r['linker_ms']['p95']:.1f} |")
            lines+=['',f"Пик cgroup с начала жизни контейнера по memory.peak — {max(s[3] for s in samples)/1e9:.2f} ГБ. "
                    f"Счётчик oom_kill — {events['oom_kill']}. Строки таблицы используют секундные отсчёты, "
                    "включая загрузку моделей. Пики RSS отдельных процессов могут складывать общие страницы несколько раз."]
    lines+=['','## Анализ ошибок','',
            'По таблицам выше, воспроизводимым через `python tools/final_linker_v2.py` и `python tools/publish_linker_v2.py`.',
            '',
            '- У NB уже обязательные правила дают 47 ложных тревог на 195 уверенно отрицательных сессиях validation. Одними весами лимит не выполнить.',
            '- У выбранной модели на Diverse test 46 преждевременных алертов. Они портят F2-timely и не входят в FP0. Отдельно 49 из 199 отрицательных сессий вызвали алерт.',
            '- На Workshops Gemma редко объединяет разные профили, но пропускает большинство положительных пар. Полнота связей 0,2731 при точности 0,9538.',
            '- На Free200 LoRA с профилями свела найденные упоминания к одному владельцу в 31 из 57 проверяемых диалогов. У выбранного варианта таких случаев 3, при этом точное разделение получилось только в 30.',
            '',
            '## Вывод и следующий шаг','',
            'Для пилота выбран GLiNER с обученной головой и профилями. На validation перевес над LoRA с профилями мал. На Diverse test и Free200 LoRA выигрывает по F2-timely. На Workshops одни профили дают сопоставимый результат. Лимит FP0 нарушен на Diverse test и Workshops. Перед автоматической блокировкой нужна независимая проверка с запасом по FP0.',
            '',
            'CPU измерен внутри процесса с прогревом, без HTTP. Первые 12 сессий validation распределены между процессами по очереди. Длина разная, клиенты внутри процесса делят модель. Число клиентов задаёт верхнюю границу конкуренции. Один проход не устанавливает SLA.']
    (DEST/'RESULTS.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    charts(report)


if __name__=='__main__':
    main()

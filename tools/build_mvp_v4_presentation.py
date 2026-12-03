"""Визуальная редакция MVP: единая сетка, два цвета текста, графики метрик."""
import argparse
import copy
import json
import math
import shutil
import sys
from pathlib import Path

import build_mvp_v3_presentation as v3

ROOT = v3.ROOT
DEST = ROOT / 'deliverables/03-mvp-2026-12-04-v4'
COMMAND = 'python -X utf8 tools/build_mvp_v4_presentation.py --print-evidence'


def build_pages(kit, evidence):
    B,I,W = kit.BLUE,kit.INK,kit.WHITE
    LINE,FILL = 'D5D9E0','EFF1F5'
    original = v3.pages(kit,evidence)
    def txt(p,x,y,w,value,size=28,bold=False,accent=False):
        p.text(x,y,w,str(value),size,B if accent else I,bold)
    def right(p,end,y,value,size=30,bold=False,accent=False):
        width=math.ceil(kit.ImageFont.truetype(str(kit.FONTS[bold]),size).getlength(str(value)))+2
        txt(p,end-width,y,width,value,size,bold,accent)
    def rule(p,y,x=80,w=1440): p.box(x,y,w,2,LINE)
    def footer(p,text):
        rule(p,754)
        txt(p,80,773,1440,text,20)
    def page(index,title,subtitle,condition):
        p=kit.Page(title,original[index-1].notes.replace(v3.COMMAND,COMMAND))
        txt(p,80,55,1440,title,48,True)
        txt(p,80,135,1440,subtitle,26)
        rule(p,194)
        footer(p,condition)
        txt(p,80,844,1350,'Session PII · MVP · 4 декабря 2026',17)
        right(p,1520,844,f'{index:02}',17)
        return p
    def percent(x): return f'{100*x:.1f}%'.replace('.',',')
    def num(x,d=2): return f'{x:.{d}f}'.replace('.',',')

    # Содержательные слайды сохраняют композицию, получают общий стиль и разделители.
    replacements={
        'Четыре направления работы — один сессионный сервис.':'Четыре направления работы над сессионным сервисом.',
        'Что планировали — и сделали':'Результаты плана MVP',
        'Следующий этап — замер полного сервиса на более мощном стенде.':'Далее: замер полного сервиса на более мощном стенде.',
        'От сообщения — к атрибутам людей и сессионному алерту.':'Обработка сообщения, связывание атрибутов и сессионный алерт.',
        'От исследовательского MVP — к финальному сравнению и публикации.':'Финальное сравнение, публикация результатов и нагрузочный замер.',
        'Есть перспективный вариант — проверить качество и устойчивость.':'Проверить качество и устойчивость перспективного варианта.',
    }
    for index in (0,1,2,3,4,10):
        p=copy.deepcopy(original[index]); p.notes=p.notes.replace(v3.COMMAND,COMMAND)
        p.title=replacements.get(p.title,p.title)
        old=p.elements; p.elements=[]
        for a in old:
            if a.kind=='text':
                value=replacements.get(a.text,a.text)
                # Синий оставлен только для алерта, результата test и ссылки.
                accent=(index==0 and value=='алерт') or (index==3 and value=='Риск и алерт') or (index==4 and a.x==1060 and a.y==260) or bool(a.link)
                p.text(a.x,a.y,a.w,value,a.size,B if accent else I,a.bold,a.link)
            else:
                if a.color=='E4F1EB': a.color=FILL
                if a.color==B and index==2: a.color=I
                p.elements.append(a)
        rule(p,194)
        rule(p,754)
        original[index]=p

    n=evidence['ner']
    p=page(6,'NER: влияние классов имени',
        'GLiNER multi-v2.1 + regexp · формат и контрольные суммы',
        'Validation: 480 сессий · классы имени и PERSON исключены с обеих сторон только во втором срезе.')
    for x,key,title,accent in [(80,'full','Все классы',False),(815,'without_names','Без ФИО и PERSON',True)]:
        p.box(x,235,705,280,W)
        txt(p,x+30,258,645,title,30,True)
        txt(p,x+30,320,645,percent(n[key]['micro']['f2']),80,True,accent)
        txt(p,x+30,437,645,'F₂ извлечения',25)
    p.box(80,555,1440,149,FILL)
    txt(p,110,575,1380,'Как сервис обрабатывает имя',29,True)
    txt(p,110,626,1380,'Неуверенное разбиение сохраняется как PERSON. Строгая метрика различает части ФИО.',27)
    original[5]=p

    p=page(7,'Линкер: сравнение методов',
        'Pairwise F₁ оценивает правильность объединения атрибутов по людям.',
        '* Есть ошибки обработки. Сравнение на общих 443 успешных test-сессиях; только совпавшие NER-упоминания.')
    left,width=380,900
    txt(p,left,240,70,'0%',22)
    right(p,left+width,240,'100%',22)
    for i,key in enumerate(('rules','gigachat','gemma')):
        m=evidence['models'][key]; y=300+i*96
        txt(p,80,y-4,280,m['label'],31,key=='gemma')
        p.box(left,y+10,width,30,FILL)
        if m['pairwise']>0: p.box(left,y+10,width*m['pairwise'],30,B if key=='gemma' else I)
        right(p,1520,y-7,percent(m['pairwise']),38,key=='gemma',key=='gemma')
    rule(p,593)
    coverage=' · '.join(f"{evidence['models'][key]['label']}: {evidence['models'][key]['completed']}/{evidence['models'][key]['total']}" for key in ('rules','gigachat','gemma'))
    txt(p,80,610,1440,'Успешно обработано: '+coverage+'*',24)
    txt(p,80,682,1440,'Лучшее связывание на общем срезе: Gemma',34,True)
    original[6]=p

    s=evidence['service']; base=s['results']['baseline']; tuned=s['results']['tuned']
    p=page(8,'Сервис: результат калибровки',
        'Gemma · одинаковые сохранённые ответы на test',
        'Веса и пороги подобраны совместно · validation: 448 успешных сессий · test: 443 успешные сессии.')
    p.box(80,230,1440,278,W)
    txt(p,110,251,1380,'F₂ своевременного алерта',31,True)
    txt(p,110,318,445,'Стандартная политика',26)
    txt(p,620,318,480,'После калибровки',26)
    txt(p,110,368,445,percent(base['timely']['f2']),79,True)
    txt(p,620,368,480,percent(tuned['timely']['f2']),79,True,True)
    p.box(1185,355,305,120,FILL)
    txt(p,1211,375,253,'+'+num(s['delta_pp']['timely'],1)+' п.п.',39,True)
    txt(p,1211,430,253,'Прирост F₂',21)
    txt(p,80,546,690,'Дополнительные показатели',25,True)
    right(p,1040,546,'Было',25)
    right(p,1320,546,'Стало',25)
    rule(p,591)
    txt(p,80,608,710,'F₂ по сессии',29)
    right(p,1040,608,percent(base['session']['f2']),29)
    right(p,1320,608,percent(tuned['session']['f2']),29)
    rule(p,657)
    txt(p,80,677,820,'Ложные алерты / 261 отрицательная сессия',28)
    right(p,1040,677,str(base['session']['fp']),29)
    right(p,1320,677,str(tuned['session']['fp']),29)
    original[7]=p

    p=page(9,'Веса и пороги риска',
        'Gemma · совместная настройка на validation',
        'Показаны оба порога и примеры весов. Полные конфигурации сохранены в sources.json.')
    bp=s['policies']['baseline']; tp=s['policies']['tuned']
    def table(x,title,rows):
        p.box(x,235,705,425,W)
        txt(p,x+28,258,649,title,31,True)
        for end,label in [(x+438,'Было'),(x+550,'Стало'),(x+674,'Δ')]: right(p,end,323,label,23)
        rule(p,368,x+28,649)
        for i,(label,before,after) in enumerate(rows):
            y=391+i*85
            txt(p,x+28,y,280,label,26)
            right(p,x+438,y,num(before),29)
            right(p,x+550,y,num(after),29,True)
            right(p,x+674,y,'+'+num(after-before),26)
            if i<len(rows)-1: rule(p,y+69,x+28,649)
    table(80,'Пороги алерта',[(label,bp[key],tp[key]) for label,key in [('Персона','person_threshold'),('Неизвестный\nвладелец','unknown_threshold')]])
    table(815,'Веса классов',[(label,bp['weights'][key],tp['weights'][key]) for label,key in [('Email','email'),('Адрес','address'),('Фамилия','last_name')]])
    txt(p,80,694,1440,'Результат определяется сочетанием весов и порогов.',32,True)
    original[8]=p

    p=page(10,'Нагрузка на локальном стенде',
        'CPU · regex + GLiNER + адаптер · без линкера',
        '* Среднее p95 по профилям и повторам. Далее: замер полного сервиса на более мощной машине.')
    def chart(x,title,units,key,maximum,accent):
        p.box(x,230,705,430,W)
        txt(p,x+28,250,649,title,29,True)
        txt(p,x+28,293,649,units,22)
        bottom,height=570,205
        for fraction in (0,.5,1):
            y=bottom-height*fraction
            rule(p,y,x+92,560)
            right(p,x+75,y-14,num(maximum*fraction,1),20)
        for i,g in enumerate(evidence['load_groups']):
            value=g[key]/1000 if key=='mean_p95_ms' else g[key]
            bx=x+160+i*175; bh=height*value/maximum
            p.box(bx,bottom-bh,70,bh,B if accent else I)
            p.box(bx-8,bottom-bh-38,120,35,W)
            right(p,bx+88,bottom-bh-38,num(value),27,True)
            txt(p,bx+24,586,65,str(g['concurrency']),25)
        txt(p,x+180,627,455,'Параллельность',21)
    chart(80,'Пропускная способность','Сессий / с','mean_rps',1.2,False)
    chart(815,'Задержка p95*','Секунды','mean_p95_ms',10,True)
    txt(p,80,690,1440,'Растёт задержка; пропускная способность почти не меняется.',32,True)
    original[9]=p
    return original


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--deps',type=Path,default=ROOT/'../presentation-deps')
    parser.add_argument('--print-evidence',action='store_true')
    args=parser.parse_args()
    DEST.mkdir(parents=True,exist_ok=True)
    preserved={str(p.relative_to(ROOT)):v3.v2.sha(p) for d in (v3.v2.OLD,v3.v2.DEST,v3.DEST) for p in d.iterdir() if p.is_file()}
    source=DEST/'sources.json'
    shutil.copyfile(v3.DEST/'sources.json',source)
    evidence=v3.v2.read(source)
    if args.print_evidence:
        print(json.dumps(evidence,ensure_ascii=False,indent=2)); return
    sys.path.insert(0,str(args.deps.resolve())); sys.path.insert(0,str(ROOT/'tools'))
    import presentation_renderer as kit
    from pptx import Presentation
    from pypdf import PdfReader,PdfWriter
    deck=build_pages(kit,evidence)
    for p in deck:
        texts=[a for a in p.elements if a.kind=='text']
        assert {a.color for a in texts} <= {kit.INK,kit.BLUE}
        assert not any('—' in a.text for a in texts),(p.title,'em dash')
        for a in texts:
            font=kit.ImageFont.truetype(str(kit.FONTS[a.bold]),a.size)
            assert all(font.getlength(line)<=a.w+1 for line in a.text.splitlines()),(p.title,a.text)
        for i,a in enumerate(texts):
            for b in texts[i+1:]:
                assert not (a.x<b.x+b.w and b.x<a.x+a.w and a.y<b.y+b.h and b.y<a.y+a.h),(p.title,a.text,b.text)
    kit.OUT=ROOT/'outputs/mvp-v4-build'; kit.render(deck)
    writer=PdfWriter(); writer.append(PdfReader(kit.OUT/'session-pii-checkpoint.pdf'))
    writer.add_metadata({'/Title':'Session PII · MVP · версия 4','/Author':'Команда проекта'})
    with (DEST/'session-pii-mvp-v4.pdf').open('wb') as stream: writer.write(stream)
    shutil.copyfile(kit.OUT/'session-pii-checkpoint.pptx',DEST/'session-pii-mvp-v4.pptx')
    shutil.copyfile(kit.OUT/'preview.png',DEST/'preview.png')
    ppt=Presentation(DEST/'session-pii-mvp-v4.pptx')
    ppt.core_properties.title='Session PII · MVP · версия 4'; ppt.save(DEST/'session-pii-mvp-v4.pptx')
    assert len(ppt.slides)==len(PdfReader(DEST/'session-pii-mvp-v4.pdf').pages)==len(deck)==11
    assert all(s.notes_slide.notes_text_frame.text.strip() for s in ppt.slides)
    assert preserved=={key:v3.v2.sha(ROOT/key) for key in preserved}
    assert v3.v2.sha(source)==v3.v2.sha(v3.DEST/'sources.json')
    speech=['# MVP: версия 4','']
    for i,p in enumerate(deck,1): speech.extend([f'## {i}. {p.title}','',p.notes,''])
    (DEST/'speech.md').write_text('\n'.join(speech),encoding='utf-8')
    v3.v2.write(DEST/'verification.json',dict(slides=11,notes=True,text_bounds=True,no_text_overlap=True,
        text_colors=[kit.INK,kit.BLUE],no_visible_em_dashes=True,previous_versions_unchanged=True,
        evidence_unchanged=True,sources_sha256=v3.v2.sha(source)))
    print('Validated: 11 slides, notes, two text colors, no overlap, unchanged evidence and previous versions')
    print(DEST)


if __name__=='__main__': main()

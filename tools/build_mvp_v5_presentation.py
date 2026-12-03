"""MVP с насыщенными акцентами результата и сохранённой сеткой версии 4."""
import argparse
import json
import math
import shutil
import sys
from pathlib import Path

import build_mvp_v4_presentation as v4

ROOT = v4.ROOT
DEST = ROOT / 'deliverables/03-mvp-2026-12-04-v5'
COMMAND = 'python -X utf8 tools/build_mvp_v5_presentation.py --print-evidence'


def scope_page(kit):
    classes_path=ROOT/'configs/annotation-classes.json'
    taxonomy=v4.v3.v2.read(classes_path)
    groups={
        'Имя, фамилия, отчество; общий PERSON.':{'first_name','last_name','patronymic','person'},
        'Пол, возраст, география, профессия/должность, организация.':{'sex','age','geography','occupation','organization'},
        'Телефон, email, адрес.':{'phone','email','address'},
        'Паспорт, СНИЛС, ИНН физлица, банковская карта.':{'passport','snils','individual_inn','bank_card'},
    }
    assert set().union(*groups.values())==set(taxonomy['classes'])
    assert set(taxonomy['out_of_scope'])=={'DATE_OF_BIRTH','RELATIONSHIP','SPECIAL_CATEGORY'}
    notes=('Границы текущего MVP сверены по configs/annotation-classes.json, src/session_pii/models.py, '
        'docs/data/annotation-guidelines.md, docs/api/docker-service-v2.md и исходной постановке '
        'docs/project/problem-statement.md. Русский обычный текстовый чат; API принимает role=user. '
        'Риск обновляется при каждом новом сообщении, факты разделяются по владельцам. '
        'Общий PERSON поддерживается наряду с частями имени, ФИО и пары частей вычисляются, '
        'а не являются отдельными спановыми классами. Возраст означает явно названные полные годы. '
        'Родство исключено как класс и основание наследования атрибутов; это не запрещает '
        'явно упомянутые атрибуты третьих лиц. Дата рождения и специальные категории вне таксономии. '
        'Код, логи, tool calls, мультимедиа, автоматическое маскирование вне заявленного сценария. '
        'Выход MVP: сущности, их владельцы, риск и алерт. Состояние хранится в памяти одного процесса. '
        'Раннее предложение mvp-scope-proposal-2026-11-05.md не использовано как актуальный список классов: '
        'оно предшествует изменениям таксономии и модельным экспериментам. '
        'Хеши источников сохранены в scope-sources.json; команды проверки указаны в README.')
    p=kit.Page('Границы MVP и классы',notes)
    B,I,W=kit.BLUE,kit.INK,kit.WHITE
    p.text(80,55,1440,p.title,48,I,True)
    p.text(80,135,1440,'Текстовый чат · накопление признаков в сессии · детекция и алерт',26,I)
    p.box(80,194,1440,2,'D5D9E0')
    p.box(80,235,610,382,W)
    p.box(720,235,800,382,W)
    p.text(108,259,554,'Сценарий MVP',31,B,True)
    p.text(748,259,744,'Какие классы считаем',31,B,True)
    def bullets(x,y,w,items,size):
        for item in items:
            p.ellipse(x,y+14,8,8,B)
            height=p.text(x+24,y,w-24,item,size,I)
            y+=height+17
        assert y-17<=605,(y,items)
    bullets(108,325,554,[
        'Русский текстовый чат пользователя с ботом.',
        'Только сообщения пользователя; риск после каждого сообщения.',
        'Пользователь и явно обозначенные третьи лица.',
    ],26)
    bullets(748,325,744,list(groups),26)
    p.box(80,650,1440,96,'E8EDFF')
    p.text(103,669,295,'За границами MVP',26,B,True)
    p.text(430,665,1060,'Дата рождения, родство, специальные категории.\nКод, логи, tool calls, мультимедиа и маскирование.',24,I)
    p.box(80,766,1440,2,'D5D9E0')
    p.text(80,785,1440,'Таксономия: annotation-classes.json · рабочая инструкция разметки и контракт сервиса',20,I)
    p.text(80,844,1350,'Session PII · MVP · 4 декабря 2026',17,I)
    p.text(1470,844,65,'04',17,I)
    return p


def build_pages(kit,evidence):
    deck=v4.build_pages(kit,evidence)
    B,I,W,PALE=kit.BLUE,kit.INK,kit.WHITE,'E8EDFF'
    def shape(x,y,w,h,color):
        temporary=kit.Page('',''); temporary.box(x,y,w,h,color)
        return temporary.elements[0]
    def text_width(text,size,bold):
        return math.ceil(kit.ImageFont.truetype(str(kit.FONTS[bold]),size).getlength(text))
    def badge_before(p,target,color=PALE,text_color=B):
        p.elements.insert(p.elements.index(target),shape(target.x-12,target.y-6,
            text_width(target.text,target.size,target.bold)+26,target.h+10,color))
        target.color=text_color

    for p in deck: p.notes=p.notes.replace(v4.COMMAND,COMMAND)
    # Повторяющиеся небольшие акценты поддерживают живой ритм всей презентации.
    for a in deck[1].elements:
        if a.kind=='text' and a.text in {'Данил','Олеся','Вова','Андрей'}: a.color=B
    for a in deck[2].elements:
        if a.kind=='polygon': a.color=B
    for a in deck[10].elements:
        if a.kind=='text' and a.text in {'1','2','3'}: a.color=B

    p=deck[5]
    for a in list(p.elements):
        if a.kind=='text' and a.text in {'Все классы','Без ФИО и PERSON'}:
            badge_before(p,a,text_color=I)
        elif a.kind=='text' and a.size==80: a.color=B

    p=deck[6]
    p.elements.insert(0,shape(60,470,1480,100,PALE))

    p=deck[7]
    # Внутри основного блока главный результат получает насыщенный фон.
    p.elements=[a for a in p.elements if not (230<=a.y<508 and a.kind!='polygon')]
    s=evidence['service']; baseline=s['results']['baseline']['timely']['f2']; tuned=s['results']['tuned']['timely']['f2']
    percent=lambda value:f'{100*value:.1f}%'.replace('.',',')
    p.text(80,230,1440,'F₂ своевременного алерта',32,I,True)
    p.box(80,290,480,218,W)
    p.text(110,315,420,'Стандартная политика',26,I)
    p.text(110,367,420,percent(baseline),78,I,True)
    p.box(590,290,930,218,B)
    p.text(620,315,480,'После калибровки',26,W)
    p.text(620,360,480,percent(tuned),88,W,True)
    p.box(1155,351,335,118,PALE)
    delta='+'+f"{s['delta_pp']['timely']:.1f}".replace('.',',')+' п.п.'
    p.text(1181,370,283,delta,40,B,True)
    p.text(1181,427,283,'Прирост F₂',21,I)

    p=deck[8]
    for a in list(p.elements):
        if a.kind=='text' and a.text=='Стало': a.color=B
        if a.kind=='text' and a.y in {391,476,561} and a.bold and any(abs(a.x+a.w-end)<1 for end in (630,1365)):
            badge_before(p,a,B,W)

    p=deck[9]
    final=evidence['load_groups'][-1]['mean_p95_ms']/1000
    final_label=f'{final:.2f}'.replace('.',',')
    for a in list(p.elements):
        if a.kind=='text' and a.text=='Секунды': a.w=200
        if a.kind=='box' and a.x in {975,1150} and a.w==70: a.color=I
        if a.kind=='text' and a.text==final_label and a.x>815:
            a.y-=30
            badge_before(p,a,B,W)
        if a.kind=='text' and a.y==690:
            a.x=102; a.w=1396
    p.elements.insert(0,shape(80,677,1440,64,PALE))
    deck.insert(3,scope_page(kit))
    for index,p in enumerate(deck,1):
        for a in p.elements:
            if a.kind=='text' and a.y==844 and a.x>1400:
                a.text=f'{index:02}'
    return deck


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--deps',type=Path,default=ROOT/'../presentation-deps')
    parser.add_argument('--print-evidence',action='store_true')
    args=parser.parse_args()
    DEST.mkdir(parents=True,exist_ok=True)
    previous=(v4.v3.v2.OLD,v4.v3.v2.DEST,v4.v3.DEST,v4.DEST)
    sha=v4.v3.v2.sha
    preserved={str(p.relative_to(ROOT)):sha(p) for d in previous for p in d.iterdir() if p.is_file()}
    source=DEST/'sources.json'
    shutil.copyfile(v4.DEST/'sources.json',source)
    evidence=v4.v3.v2.read(source)
    if args.print_evidence:
        print(json.dumps(evidence,ensure_ascii=False,indent=2)); return
    sys.path.insert(0,str(args.deps.resolve())); sys.path.insert(0,str(ROOT/'tools'))
    import presentation_renderer as kit
    from pptx import Presentation
    from pypdf import PdfReader,PdfWriter
    deck=build_pages(kit,evidence)
    for p in deck:
        texts=[a for a in p.elements if a.kind=='text']
        assert {a.color for a in texts}<={kit.INK,kit.BLUE,kit.WHITE}
        assert not any('—' in a.text for a in texts)
        for a in texts:
            font=kit.ImageFont.truetype(str(kit.FONTS[a.bold]),a.size)
            assert all(font.getlength(line)<=a.w+1 for line in a.text.splitlines()),(p.title,a.text)
            assert a.x>=0 and a.y>=0 and a.x+a.w<=1600 and a.y+a.h<=900
            if a.color==kit.WHITE:
                assert any(b.color==kit.BLUE and b.kind in {'box','roundbox'} and b.x<=a.x and b.y<=a.y
                    and b.x+b.w>=a.x+a.w and b.y+b.h>=a.y+a.h for b in p.elements),(p.title,'white text background')
        for i,a in enumerate(texts):
            for b in texts[i+1:]:
                assert not(a.x<b.x+b.w and b.x<a.x+a.w and a.y<b.y+b.h and b.y<a.y+a.h),(p.title,a.text,b.text)
    kit.OUT=ROOT/'outputs/mvp-v5-build'; kit.render(deck)
    writer=PdfWriter(); writer.append(PdfReader(kit.OUT/'session-pii-checkpoint.pdf'))
    writer.add_metadata({'/Title':'Session PII · MVP · версия 5','/Author':'Команда проекта'})
    with (DEST/'session-pii-mvp-v5.pdf').open('wb') as stream: writer.write(stream)
    shutil.copyfile(kit.OUT/'session-pii-checkpoint.pptx',DEST/'session-pii-mvp-v5.pptx')
    shutil.copyfile(kit.OUT/'preview.png',DEST/'preview.png')
    ppt=Presentation(DEST/'session-pii-mvp-v5.pptx')
    ppt.core_properties.title='Session PII · MVP · версия 5'; ppt.save(DEST/'session-pii-mvp-v5.pptx')
    assert len(ppt.slides)==len(PdfReader(DEST/'session-pii-mvp-v5.pdf').pages)==len(deck)==12
    assert all(s.notes_slide.notes_text_frame.text.strip() for s in ppt.slides)
    assert preserved=={key:sha(ROOT/key) for key in preserved}
    assert sha(source)==sha(v4.DEST/'sources.json')
    speech=['# MVP: версия 5','']
    for i,p in enumerate(deck,1): speech.extend([f'## {i}. {p.title}','',p.notes,''])
    (DEST/'speech.md').write_text('\n'.join(speech),encoding='utf-8')
    sources=['configs/annotation-classes.json','src/session_pii/models.py','docs/data/annotation-guidelines.md',
        'docs/api/docker-service-v2.md','docs/project/problem-statement.md']
    v4.v3.v2.write(DEST/'scope-sources.json',dict(taxonomy=v4.v3.v2.read(ROOT/sources[0]),
        sources=[dict(path=path,sha256=sha(ROOT/path)) for path in sources]))
    v4.v3.v2.write(DEST/'verification.json',dict(slides=12,notes=True,text_bounds=True,no_text_overlap=True,
        white_text_on_blue=True,text_colors=[kit.INK,kit.BLUE,kit.WHITE],no_visible_em_dashes=True,
        scope_classes_match_config=True,scope_sources_sha256=sha(DEST/'scope-sources.json'),
        previous_versions_unchanged=True,evidence_unchanged=True,sources_sha256=sha(source)))
    print('Validated: 12 slides, scope classes, notes, text bounds, accent contrast; metric evidence unchanged')
    print(DEST)


if __name__=='__main__': main()

"""Экспериментальный линкер. Роль упоминания и профиль внутри одного диалога."""
from collections import Counter, defaultdict
from math import log
import re

WORD=re.compile('[а-яё]+',re.I)
BOUNDARY=re.compile(r'[.!?;](?:\s+|$)|\n')
SELF=re.compile(r'\b(?:я|мне|меня|мной|себя|себе|мо[яийею]|мо(?:ей|их|им|его)|сво[яийею])\b')
THIRD=re.compile(r'\b(?:ему|ей|его|ее|него|нее|ним|ней|он|она|их|им)\b')
SHARE=re.compile(r'\b(?:на двоих|оба|обе|обоих|вдвоем|совместн\w*|общ\w*)\b')
SERVICE=re.compile(r'\b(?:офис\w*|организаци\w*|служб\w*|приемн\w*|дежурн\w*|справочн\w*|секретариат\w*|поддержк\w*|регистратур\w*)\b')
UNSURE=re.compile(r'\b(?:не знаю|неясно|неизвестн\w*|без (?:подписи|автора)|нет подписи|подписи нет|чей|чья|чье|не мо\w*|не помню)\b')
CONTACT={'phone','email'}

def hide(text,spans):
    # Сохраняем границы при маскировании, включая точки в электронной почте.
    masked=list(text)
    for other in spans:
        masked[other['start']:other['end']]=' '*(other['end']-other['start'])
    return ''.join(masked)

def context(text,spans,e,previous):
    masked=hide(text,spans)
    left=BOUNDARY.split(masked[:e['start']])[-1]
    right=BOUNDARY.split(masked[e['end']:])[0]
    cue=(left+' '+right).casefold().replace('ё','е')
    if not WORD.search(cue) and previous:
        cue=previous.casefold().replace('ё','е')
    return cue

def features(cue,kind):
    words=WORD.findall(cue)
    bag=['type='+kind]+['w='+w for w in words]
    for name,pattern in [('self',SELF),('other',THIRD),('joint',SHARE),('service',SERVICE),('unknown',UNSURE)]:
        bag.append(name+'='+str(bool(pattern.search(cue))))
    return bag

def train(rows):
    counts=Counter()
    freq=defaultdict(Counter)
    for row in rows:
        assert row['split']=='train'
        # Только для генератора diverse: a — говорящий. На входе модели этих ID нет.
        groups=defaultdict(list)
        for e in row['gold']['entities']:
            groups[e['message_id']].append(e)
        previous=''
        for msg in row['gold']['messages']:
            spans=groups[msg['id']]
            for e in spans:
                who=e['person_id']
                label=('service' if e['id'] in row['gold_service_contacts'] else
                       'unknown' if not who else 'shared' if isinstance(who,list) else
                       'speaker' if who=='a' else 'other')
                counts[label]+=1
                freq[label].update(features(context(msg['text'],spans,e,previous),e['type']))
            previous=hide(msg['text'],spans)
    return dict(counts=counts,freq=freq)

class ProfileLinker:
    def __init__(self,model):
        self.prior={k:log(n) for k,n in model['counts'].items()}
        self.weights={}
        vocab=set().union(*(c.keys() for c in model['freq'].values()))
        for label,c in model['freq'].items():
            total=sum(c.values())+len(vocab)
            self.weights[label]={k:log((c.get(k,0)+1)/total) for k in vocab}
        # Убираем из сопоставления общеупотребительные слова и лексику контактов.
        # Обращение к родственнику может встречаться и у общего контакта.
        # Сохраняем такие слова, пока они не встречаются в других контекстах.
        self.common={k[2:] for k in vocab if k.startswith('w=') and
                     any(k in model['freq'][role] for role in ('speaker','unknown','service'))}

    def classify(self,cue,kind):
        if kind in CONTACT:
            if UNSURE.search(cue):
                return 'unknown'
            if SERVICE.search(cue):
                return 'service'
            if SHARE.search(cue) and (SELF.search(cue) or 'двоих' in cue or 'вдвоем' in cue):
                return 'shared'
        if THIRD.search(cue) and not SELF.search(cue):
            return 'other'
        tokens=features(cue,kind)
        allowed=['speaker','other']+(['unknown','service','shared'] if kind in CONTACT else [])
        return max(allowed,key=lambda k:self.prior[k]+sum(self.weights[k].get(w,0) for w in tokens))

    def session(self):
        """Для каждого диалога создать свой объект, параметры модели общие."""
        return ProfileSession(self)

    def predict(self,messages,candidates):
        groups=defaultdict(list)
        for e in candidates:
            groups[e['message_id']].append({k:e[k] for k in ('message_id','type','start','end')})
        session=self.session()
        return [e for m in messages for e in session.step(m['text'],groups[m['id']])]


class ProfileSession:
    def __init__(self,model):
        self.model=model
        self.profiles={}
        self.previous=''

    def step(self,text,spans):
        out=[]
        for e in spans:
            cue=context(text,spans,e,self.previous)
            role=self.model.classify(cue,e['type'])
            owner=None
            if role=='speaker':
                owner='speaker'
            elif role in ('other','shared'):
                tokens={w for w in WORD.findall(cue) if len(w)>=4 and w not in self.model.common
                        and not SELF.fullmatch(w) and not SHARE.fullmatch(w)}
                scores={k:len(tokens & history) for k,history in self.profiles.items()}
                best=max(scores.values(),default=0)
                choices=[k for k,v in scores.items() if v==best and best]
                if len(choices)==1:
                    owner=choices[0]
                elif THIRD.search(cue) and len(self.profiles)==1:
                    owner=next(iter(self.profiles))
                else:
                    owner=f'other-{len(self.profiles)+1}'
                self.profiles.setdefault(owner,set()).update(tokens)
                if role=='shared':
                    owner=['speaker',owner]
            out.append(dict(e,person_id=owner,service_contact=role=='service'))
        self.previous=hide(text,spans)
        return out

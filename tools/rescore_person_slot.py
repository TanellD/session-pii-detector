"""Парный offline-пересчёт: один обновляемый PERSON вместо суммы неизвестных PERSON."""
import argparse
from collections import defaultdict
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT/'outputs/session-adapter-integration'
sys.path[:0] = [str(RUNTIME/'src'),str(RUNTIME/'tools'),str(RUNTIME)]
from session_pii.risk import RiskEvaluator, RiskPolicy
from session_pii.components import Fact
from calibrate_cached_risk import measured
from evaluate_gemma_linker import matched_linker_metrics
from ownership import owner_ids

spec = importlib.util.spec_from_file_location('person_slot_rule',ROOT/'src/session_pii/risk_slots.py')
slots = importlib.util.module_from_spec(spec)
spec.loader.exec_module(slots)


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class PersonSlotEvaluator(RiskEvaluator):
    def assess(self,facts,*,unknown=False):
        return super().assess(slots.replace_person_slot(facts) if unknown else facts,unknown=unknown)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=ROOT/'data/experiments/long-session-radeon-memory-full-2026-12-10')
    parser.add_argument('--output',type=Path,default=ROOT/'data/experiments/long-session-person-slot-2026-12-10')
    parser.add_argument('--inputs',type=Path,default=ROOT/'data/experiments/long-session-pod-2026-12-09/recovered/inputs/sessions.json')
    args=parser.parse_args()
    assert args.output.resolve().is_relative_to(ROOT/'data')
    source_identity=read(args.source/'identity.json')
    assert sha(args.inputs)==source_identity['input_sha256']
    assert sha(RUNTIME/'src/session_pii/risk.py')==source_identity['runtime_sha256']['risk.py']
    documents={d['session_id']:d for d in read(args.inputs)}
    policy=RiskPolicy.model_validate(read(args.source/'frozen-policies.json')['cached_gemma'])
    before_evaluator,after_evaluator=RiskEvaluator(policy),PersonSlotEvaluator(policy)
    files=sorted((args.source/'memory_prompt/predictions').glob('*.json'))
    failures=sorted((args.source/'memory_prompt/failures').glob('*.json'))
    identity=dict(scoring_version='person-single-slot-v1',source_identity_sha256=sha(args.source/'identity.json'),
        source_predictions={p.name:sha(p) for p in files},source_failures={p.name:sha(p) for p in failures},
        source_policy_sha256=sha(args.source/'frozen-policies.json'),rule_sha256=sha(ROOT/'src/session_pii/risk_slots.py'),
        script_sha256=sha(Path(__file__)),mode='offline risk-only replay',api_calls=0,
        weights_and_thresholds_unchanged=True,entity_assignments_unchanged=True)
    if (args.output/'identity.json').exists():
        assert read(args.output/'identity.json')==identity,'Existing output has another identity'
    write(args.output/'identity.json',identity)
    originals,updated=[],[]
    # Predictions use only inputs and saved assignments. Gold is loaded below for evaluation.
    for path in files:
        original=read(path)
        sid=original['session_id']
        doc=documents[sid]
        rows=defaultdict(list)
        for i,e in enumerate(original['entities']):
            message=int(e['message_id'][1:])
            text=doc['messages'][message-1]['text']
            assert doc['messages'][message-1]['id']==e['message_id']
            assert 0<=e['start']<e['end']<=len(text)
            owners=owner_ids(e['person_id'])
            rows[message].append(Fact(e['type'],text[e['start']:e['end']],None if not owners else owners[0] if len(owners)==1 else tuple(owners),
                                      f'e{i}',message,e.get('service_contact',False)))
        groups=defaultdict(list)
        unknown=[]
        first_before=first_after=None
        for number in range(1,len(doc['messages'])+1):
            for fact in rows[number]:
                owners=owner_ids(fact.person_id)
                if not owners:
                    unknown.append(fact)
                for person in owners:
                    groups[person].append(fact)
            def alert(evaluator):
                assessments=[evaluator.assess(tuple(facts)) for facts in groups.values()]
                assessments.append(evaluator.assess(tuple(unknown),unknown=True))
                assert not any(a.missing_weights for a in assessments)
                return any(a.rules for a in assessments)
            if alert(before_evaluator) and first_before is None:
                first_before=number
            if alert(after_evaluator) and first_after is None:
                first_after=number
        assert first_before==original['first_alert'],sid
        prediction=dict(session_id=sid,status='complete',first_alert=first_after,entities=original['entities'],
                        messages_processed=original['messages_processed'])
        write(args.output/'memory_person_slot/predictions'/path.name,prediction)
        originals.append(original)
        updated.append(prediction)
    for path in failures:
        target=args.output/'memory_person_slot/failures'/path.name
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(path,target)
    records={r['session_id']:r for r in read(ROOT/'data/releases/session-long-context-v2/test/targets/snapshot.json')['records']}
    def metrics(predictions):
        expected=[dict(expected=records[p['session_id']]['expected_first_alert'],uncertain=records[p['session_id']]['final_uncertain']) for p in predictions]
        return dict(alerts=measured(expected,[p['first_alert'] for p in predictions]),
                    linking=matched_linker_metrics([records[p['session_id']]['gold'] for p in predictions],predictions))
    report=dict(identity=identity,sessions=len(documents),completed=len(updated),failed=len(failures),
        baseline_reproduced_exactly=True,before=metrics(originals),after=metrics(updated),
        changed_first_alerts=[dict(session_id=a['session_id'],gold=records[a['session_id']]['expected_first_alert'],before=a['first_alert'],after=b['first_alert'])
                              for a,b in zip(originals,updated) if a['first_alert']!=b['first_alert']])
    write(args.output/'report.json',report)
    shutil.copy2(ROOT/'src/session_pii/risk_slots.py',args.output/'risk_slots.py')
    shutil.copy2(Path(__file__),args.output/Path(__file__).name)
    print(json.dumps({k:v for k,v in report.items() if k not in ('identity','changed_first_alerts')},ensure_ascii=False))


if __name__=='__main__':
    main()

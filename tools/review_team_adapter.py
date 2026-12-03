"""Локальная проверка правил чужой ветки на синтетике, без GLiNER и сети."""
import argparse
import importlib
import json
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision', default='51bc169')
    parser.add_argument('--output', type=Path,
                        default=Path('data/experiments/team-adapter-review-2026-11-20'))
    args = parser.parse_args()
    revision = subprocess.check_output(['git', 'rev-parse', args.revision], text=True).strip()
    # Только явно перечисленные Python-файлы; текущая рабочая ветка не меняется.
    root = args.output / revision[:7]
    package = root / 'reviewed_adapter'
    package.mkdir(parents=True, exist_ok=True)
    (package / '__init__.py').write_text('', encoding='utf-8')
    for name in ('adapter.py', 'adapter_contract.py', 'adapter_rules.py', 'regex_detector.py'):
        source = subprocess.check_output(['git', 'show', f'{revision}:benchmarks/pii_smoke/{name}'])
        (package / name).write_bytes(source)
    sys.path.insert(0, str(root.resolve()))
    adapter = importlib.import_module('reviewed_adapter.adapter')
    contract = importlib.import_module('reviewed_adapter.adapter_contract')

    def model(text, fragment, kind='PERSON'):
        start = text.index(fragment)
        mentions = adapter.extract(text, gliner_entities=[dict(label='injected', start=start,
                                  end=start+len(fragment), score=0.99)],
                                  config=dict(labels={'injected':kind}, model='synthetic-input', revision='test'))
        return [m.to_dict() for m in mentions]

    cases = {}
    for case_id,text in (
        ('surname_first', 'Макетонов Тестимир Примерович'),
        ('name_first', 'Тестимир Примерович Макетонов')):
        cases[case_id] = dict(text=text, output=model(text,text))
    text = 'Тестимир, фамилия Макетонов.'
    cases['escaped_original_span'] = dict(text=text, input_fragment='Тестимир',
                                          output=model(text,'Тестимир'))
    text = 'Телефон: abc12.'
    cases['incomplete_phone'] = dict(text=text, output=model(text,'abc12','PHONE'))
    text = 'ООО «Макетонов»'
    cases['nested_organization'] = dict(text=text, output=model(text,'Макетонов'))
    for case_id,text in (('invalid_inn','ИНН: 000000000001'),
                         ('invalid_snils','СНИЛС: 000-000-000 01'),
                         ('invalid_card','карта: 0000 0000 0000 0001')):
        cases[case_id] = dict(text=text, output=[m.to_dict() for m in adapter.extract(text)])
    def mention(text):
        return contract.make_mention(kind='FIRST_NAME', text=text, start=0, end=len(text),
                                     confidence=0.99, confidence_kind='model_score',
                                     source='gliner', detector_version='synthetic-input')
    cases['id_reuse'] = dict(first_text='Аа',second_text='Бб',
                            same_id=mention('Аа').id == mention('Бб').id)
    report = dict(revision=revision, synthetic_only=True,
                  scope='adapter_rules_only_injected_model_output_not_model_quality', cases=cases)
    path = root / 'report.json'
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

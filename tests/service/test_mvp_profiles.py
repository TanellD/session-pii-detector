"""Замороженные политики и подключаемый конфиг соответствуют выбранным моделям."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from session_pii.gemma_linker import GemmaSettings
from session_pii.risk import RiskPolicy


class MVPProfileTests(unittest.TestCase):
    def test_model_policies_match_frozen_validation_selection(self):
        evidence=json.loads((ROOT/'deliverables/03-mvp-2026-12-04-v5/sources.json').read_text(encoding='utf-8'))
        for model in ('gemma','gigachat'):
            with self.subTest(model=model):
                path=ROOT/f'configs/runtime-risk-{model}-validation-joint.json'
                saved=json.loads(path.read_text(encoding='utf-8'))
                policy=RiskPolicy.model_validate(saved)
                self.assertEqual(policy.model_dump(),evidence['calibration'][model])

    def test_gigachat_template_loads_with_its_own_key_and_strict_array(self):
        with patch.dict(os.environ,{'RUNPOD_LLM_API_KEY':'synthetic-test-only'},clear=True):
            settings=GemmaSettings.from_env(ROOT/'configs/linker-gigachat-array-v3.example.json')
        self.assertEqual(settings.model,'ai-sage/GigaChat3-10B-A1.8B-bf16')
        self.assertEqual(settings.assignment_schema,'array-v3')
        self.assertEqual(settings.max_tokens,4096)
        self.assertEqual(settings.api_key,'synthetic-test-only')


if __name__=='__main__': unittest.main()

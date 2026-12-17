"""Загрузка зафиксированной конфигурации head_profile без сетевых запросов."""
import hashlib
import json
import os
from pathlib import Path

from .risk import RiskEvaluator

ROOT = Path(__file__).resolve().parents[2]


def verify_artifacts():
    manifest = json.loads((ROOT / 'configs/profile-checksums.json').read_text('utf8'))
    for group, variable in (('base', 'PII_GLINER25_DIR'), ('bundle', 'PII_PROFILE_BUNDLE')):
        if not os.environ.get(variable):
            raise ValueError(f'{variable} is required for the profile linker')
        folder = Path(os.environ[variable])
        for filename, expected in manifest[group].items():
            with (folder / filename).open('rb') as stream:
                actual = hashlib.file_digest(stream, 'sha256').hexdigest()
            if actual != expected:
                raise ValueError(f'Invalid profile artifact: {group}/{filename}')


class ProfileRuntime:
    """Модель общая, история передаётся только для текущей сессии."""

    def __init__(self):
        self.model = None

    def initialize(self):
        verify_artifacts()
        from tools.checkpoint_runtime.profile_decide import configured_linker
        model, calibrated = configured_linker()
        self.model = model
        # Сохраняем правила учёта PERSON действующего сервиса.
        return RiskEvaluator(calibrated.policy)

    def advance(self, message, candidates, state):
        if self.model is None:
            raise RuntimeError('Profile linker is not initialized')
        return self.model.advance(message, candidates, state)

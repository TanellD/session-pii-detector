"""Пути к фиксированному окружению оценки PR 63."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RT = ROOT/'outputs/pr63-gliner25-zero'
MODEL = ROOT/'data/experiments/gliner25-ownership-2026-12-14'
sys.path[:0] = [str(RT/'tools'), str(RT/'src'), str(RT)]
from run_linker_benchmark import read, write, sha

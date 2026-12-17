"""Синтетический пример для статьи. Ответы детекторов и линкера заданы явно."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from fastapi.testclient import TestClient
from session_pii.app import create_app
from session_pii.components import DetectionResult, LinkResult
from session_pii.models import Span


class FixtureDetector:
    def __init__(self, targets):
        self.targets = targets

    def detect(self, message):
        spans = []
        for word, kind in self.targets.items():
            start = message.text.find(word)
            if start >= 0:
                spans.append(Span(type=kind, start=start, end=start + len(word)))
        return DetectionResult(tuple(spans))


class FixtureLinker:
    def link(self, message, candidates, known_facts):
        owner = "p2" if message.message_id == 2 or "её почта" in message.text else "p1"
        return LinkResult(tuple(owner for _ in candidates))


def demo(recipient):
    ner = FixtureDetector({"Анна": "first_name", "Вера": "first_name", "Орлова": "last_name"})
    regexp = FixtureDetector({"course@example.invalid": "email"})
    app = create_app(ner=ner, regexp=regexp, linker=FixtureLinker())
    messages = ["Я Анна, хочу записаться на курс.", "Со мной придёт сестра Вера.",
                "Давайте на субботу.", "Моя фамилия Орлова.",
                f"Вот {recipient} почта для материалов — course@example.invalid."]
    with TestClient(app) as client:
        state = client.post("/v1/sessions", json={"session_id": "course"}).raise_for_status().json()
        for i, text in enumerate(messages, 1):
            payload = dict(session_id="course", session_epoch=state["session_epoch"],
                           expected_state_version=state["state_version"],
                           message=dict(message_id=i, text=text))
            state = client.post("/v1/analyze", json=payload).raise_for_status().json()
            v = state["verdict"]
            assert v["coverage_complete"] and state["state_version"] == i
            expected = 5 if recipient == "моя" and i == 5 else None
            assert v["first_alert_message_id"] == expected
            print(i, text, {k: r["risk_score"] for k, r in v["person_risks"].items()},
                  v["first_alert_message_id"], v["first_alert_reason"])
        assert client.post("/v1/analyze", json=payload).json() == state
        payload["message"]["text"] = "Другой запрос"
        assert client.post("/v1/analyze", json=payload).status_code == 409


if __name__ == "__main__":
    demo("моя")
    demo("её")

"""Replay one synthetic message through the measured image's NER/normalizer.

Stop the measured service first: the probe starts a separate model process.
"""

import argparse
import json
import subprocess
from pathlib import Path

PROBE = """
import hashlib,json,sys
from session_pii.detectors import DetectorSettings,build_detectors
from session_pii.models import Message,Candidate
from session_pii.normalization import resolve,overlaps,winner
payload=json.load(sys.stdin)
ner,_=build_detectors(DetectorSettings.from_env())
ner.initialize()
message=Message(message_id=payload['message_id'],role='user',text=payload['text'])
detection=ner.detect(message)
deduplicated={(span.start,span.end,span.type):span for span in detection.spans}
candidates=tuple(Candidate(**deduplicated[key].model_dump(),sources=('ner',))
                 for key in sorted(deduplicated))
result={'session_id':payload['session_id'],'message_id':payload['message_id'],
        'text_sha256':hashlib.sha256(payload['text'].encode()).hexdigest(),
        'spans':[{'type':s.type,'start':s.start,'end':s.end} for s in candidates]}
try:
    kept,_=resolve(candidates)
    result.update(status='ok',kept=len(kept))
except Exception as error:
    result.update(status='failed',error_type=type(error).__name__,error=str(error))
    result['unresolved_pairs']=[
        [{'type':s.type,'start':s.start,'end':s.end} for s in (a,b)]
        for i,a in enumerate(candidates) for b in candidates[i+1:]
        if overlaps(a,b) and winner(a,b) is None]
print(json.dumps(result))
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--session-id", default="synth-568413")
    parser.add_argument("--message-id", type=int, default=3)
    parser.add_argument("--image", required=True)
    parser.add_argument("--model-volume", default="pii-docker-service-v2-gliner-model")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    documents = json.loads(args.dataset.read_text(encoding="utf-8"))
    document = next(d for d in documents if d["session_id"] == args.session_id)
    payload = {
        "session_id": args.session_id,
        "message_id": args.message_id,
        "text": document["messages"][args.message_id - 1]["text"],
    }
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--pull",
            "never",
            "--network",
            "none",
            "--read-only",
            "--tmpfs",
            "/tmp",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--memory",
            "4g",
            "--mount",
            f"type=volume,source={args.model_volume},target=/models/gliner,readonly",
            "--env",
            "PII_MODEL_DIR=/models/gliner",
            "--env",
            "PII_DETECTOR_MODE=gliner",
            "--env",
            "PII_ADAPTER_REVISION=v2",
            "--env",
            "PII_TORCH_THREADS=2",
            "--entrypoint",
            "python",
            args.image,
            "-c",
            PROBE,
        ],
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=240,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.with_suffix(".log").write_text(result.stderr, encoding="utf-8")
    result.check_returncode()
    report = json.loads(result.stdout.strip().splitlines()[-1])
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

"""Запустить Gemma 4 26B на явном маршруте OpenRouter через Caila."""

from pathlib import Path
import sys

import validate_caila_linkers as runner

MODEL = 'google/gemma-4-26b-a4b-it'
ROUTE = 'just-ai/openrouter-proxy/' + MODEL
ENDPOINT = 'https://caila.io/api/adapters/openai'


def main():
    run = runner.run
    complete = runner.caila_completion
    launcher_digest = runner.sha256(Path(__file__).read_bytes())

    def routed_completion(settings, body):
        return complete(settings, dict(body, model=ROUTE))

    def audited_run(args, docs, prepared, identity, *evaluators):
        if args.model != [MODEL] or 'package' not in identity:
            raise ValueError('Этот маршрут предназначен для Gemma 4 26B на cheap-linker-benchmark')
        identity.update(routed_model=ROUTE, route_launcher_sha256=launcher_digest)
        return run(args, docs, prepared, identity, *evaluators)

    runner.ENDPOINT = ENDPOINT
    runner.caila_completion = routed_completion
    runner.run = audited_run
    sys.argv[1:1] = ['--model', MODEL]
    return runner.main()


if __name__ == '__main__':
    sys.exit(main())

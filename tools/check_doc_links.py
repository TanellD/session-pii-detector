"""Проверить локальные inline-ссылки Markdown в текущем checkout."""

from pathlib import Path
import re
import subprocess
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r'\[[^\]\n]*\]\((<[^>]+>|[^)\n]+)\)')


def main():
    names = subprocess.check_output(
        ['git', 'ls-files', '--cached', '--others', '--exclude-standard', '--', '*.md'],
        cwd=ROOT, text=True, encoding='utf-8',
    ).splitlines()
    errors = []
    checked = 0
    files = 0
    for name in sorted(set(names)):
        source = ROOT / name
        if not source.is_file():
            continue
        files += 1
        # Карточка становится README в корне HF-выпуска; docs/ копируется туда.
        base = ROOT if name == 'docs/data/dataset-card.md' else source.parent
        fence = None
        for line_number, line in enumerate(source.read_text(encoding='utf-8').splitlines(), 1):
            marker = re.match(r'^\s*(`{3,}|~{3,})', line)
            if marker:
                token = marker.group(1)
                if fence is None:
                    fence = token
                elif token[0] == fence[0] and len(token) >= len(fence):
                    fence = None
                continue
            if fence:
                continue
            for match in LINK.finditer(line):
                raw = match.group(1).strip()
                target = raw[1:-1] if raw.startswith('<') else raw.split(' "', 1)[0]
                url = urlsplit(target)
                if url.scheme or url.netloc or not url.path:
                    continue
                checked += 1
                if not (base / unquote(url.path)).exists():
                    errors.append(f'{name}:{line_number}: {target}')
    for error in errors:
        print(error)
    print(f'Markdown files: {files}; local links: {checked}; missing targets: {len(errors)}')
    return bool(errors)


if __name__ == '__main__':
    raise SystemExit(main())

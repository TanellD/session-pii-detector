"""Run the pinned PR52 load generator on the shared HF test split."""

import argparse
import hashlib
import json
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean


def sample_resources(source, project, output, stopped):
    listed = subprocess.run(
        [
            "docker",
            "compose",
            "-p",
            project,
            "-f",
            "compose.runtime.yaml",
            "-f",
            "compose.gliner.yaml",
            "ps",
            "-q",
            "pii-service",
        ],
        cwd=source,
        capture_output=True,
        text=True,
        timeout=20,
    )
    container = listed.stdout.strip()
    if not container:
        return
    with output.open("w", encoding="utf-8") as samples:
        while not stopped.is_set():
            try:
                result = subprocess.run(
                    [
                        "docker",
                        "stats",
                        "--no-stream",
                        "--format",
                        "{{json .}}",
                        container,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                sample = {
                    "at": datetime.now(timezone.utc).isoformat(),
                    "stats": json.loads(result.stdout),
                }
                samples.write(json.dumps(sample) + "\n")
                samples.flush()
            except (subprocess.TimeoutExpired, ValueError) as error:
                samples.write(json.dumps({"error": str(error)}) + "\n")
            stopped.wait(5)


def summarize(output, source=None):
    rows = []
    for path in sorted(output.glob("*/**/report.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        latency = report["latency"]["client_round_trip_successful"]
        resources = []
        resource_path = path.parent.parent / "resources.jsonl"
        started = datetime.fromisoformat(report["run"]["started_at"])
        ended = started + timedelta(seconds=report["run"]["window_elapsed_seconds"])
        if resource_path.exists():
            for line in resource_path.read_text(encoding="utf-8").splitlines():
                sample = json.loads(line)
                if (
                    "stats" in sample
                    and started <= datetime.fromisoformat(sample["at"]) <= ended
                ):
                    resources.append(sample)
        rows.append(
            {
                "run": path.relative_to(output).as_posix(),
                "profile": report["config"]["profile"],
                "concurrency": report["config"]["concurrency"],
                "rps": report["throughput"]["analysis_requests_per_second"],
                "latency": latency,
                "stages": report["latency"]["stages_successful"],
                "throughput": report["throughput"],
                "errors": report["errors"],
                "run_timing": report["run"],
                "resources_in_window": resources,
            }
        )
    (output / "summary.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "| Profile | C | Run | N | RPS | p50 ms | p95 ms | p99 ms |",
        "|---|---:|---|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        latency = row["latency"]
        profile = row["profile"]["name"]
        lines.append(
            f"| {profile} | {row['concurrency']} | {row['run'].split('/')[0]} | "
            f"{latency['observations']} | {row['rps']} | {latency['p50_ms']} | "
            f"{latency['p95_ms']} | {latency['p99_ms']} |"
        )
    (output / "table.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    groups = []
    for concurrency in sorted({row["concurrency"] for row in rows}):
        selected = [row for row in rows if row["concurrency"] == concurrency]
        groups.append(
            {
                "concurrency": concurrency,
                "runs": len(selected),
                "mean_rps": mean(row["rps"] for row in selected),
                "mean_p50_ms": mean(row["latency"]["p50_ms"] for row in selected),
                "mean_p95_ms": mean(row["latency"]["p95_ms"] for row in selected),
                "mean_p99_ms": mean(row["latency"]["p99_ms"] for row in selected),
                "p95_min_ms": min(row["latency"]["p95_ms"] for row in selected),
                "p95_max_ms": max(row["latency"]["p95_ms"] for row in selected),
                "mean_ner_p95_ms": mean(
                    row["stages"]["ner"]["p95_ms"] for row in selected
                ),
                "window_successes": sum(
                    row["latency"]["observations"] for row in selected
                ),
                "tail_successes": sum(
                    row["throughput"]["tail_successful_analysis_requests"]
                    for row in selected
                ),
                "window_statuses": {
                    code: sum(
                        row["errors"]["window_statuses"].get(code, 0)
                        for row in selected
                    )
                    for code in sorted(
                        {
                            code
                            for row in selected
                            for code in row["errors"]["window_statuses"]
                        }
                    )
                },
                "window_timeouts": sum(
                    row["errors"]["window_timeouts"] for row in selected
                ),
                "window_network_errors": sum(
                    row["errors"]["window_network_errors"] for row in selected
                ),
            }
        )
    (output / "aggregate.json").write_text(
        json.dumps(groups, indent=2) + "\n", encoding="utf-8"
    )
    if source is not None:
        baseline = []
        baseline_file = source / "docs/experiments/2026-12-02-gliner-load-matrix.md"
        for line in baseline_file.read_text(encoding="utf-8").splitlines():
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if len(cells) != 9 or cells[0] not in {"short", "mixed", "long"}:
                continue
            try:
                baseline.append(
                    {
                        "concurrency": int(cells[1]),
                        "rps": float(cells[5]),
                        "p95_ms": float(cells[6].split("/")[1]),
                    }
                )
            except (ValueError, IndexError):
                continue
        if len(baseline) != 18:
            raise ValueError("Expected 18 baseline rows in pinned Olesya report")
        comparison = [
            "| C | Our mean RPS | Our mean p95 ms | Our NER p95 ms | Olesya mean RPS | Olesya mean p95 ms |",
            "|---:|---:|---:|---:|---:|---:|",
        ]
        for group in groups:
            reference = [
                row for row in baseline if row["concurrency"] == group["concurrency"]
            ]
            ref_rps = (
                f"{mean(row['rps'] for row in reference):.3f}" if reference else "—"
            )
            ref_p95 = (
                f"{mean(row['p95_ms'] for row in reference):.3f}" if reference else "—"
            )
            comparison.append(
                f"| {group['concurrency']} | {group['mean_rps']:.3f} | "
                f"{group['mean_p95_ms']:.3f} | {group['mean_ner_p95_ms']:.3f} | "
                f"{ref_rps} | {ref_p95} |"
            )
        (output / "comparison.md").write_text(
            "\n".join(comparison) + "\n", encoding="utf-8"
        )
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:8042")
    parser.add_argument("--project", default="pii-hf-stress-20261202")
    parser.add_argument("--summarize-only", action="store_true")
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.summarize_only:
        summarize(args.output, args.source)
        print((args.output / "table.md").read_text(encoding="utf-8"))
        print((args.output / "aggregate.json").read_text(encoding="utf-8"))
        print((args.output / "comparison.md").read_text(encoding="utf-8"))
        return
    manifest = {
        "dataset_sha256": hashlib.sha256(args.dataset.read_bytes()).hexdigest(),
        "source_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=args.source, text=True
        ).strip(),
        "source_status": subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=args.source, text=True
        ).strip(),
        "generator_sha256": hashlib.sha256(
            (args.source / "tools/run_docker_load.py").read_bytes()
        ).hexdigest(),
    }
    (args.output / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    matrix = [
        (profile, concurrency, repeat)
        for repeat in (1, 2)
        for profile in ("short", "mixed", "long")
        for concurrency in (1, 4, 8)
    ]
    matrix += [("mixed", concurrency, 1) for concurrency in (16, 32)]
    matrix += [("mixed", 40, 1)]
    for index, (profile, concurrency, repeat) in enumerate(matrix, 1):
        output = args.output / f"{index:02d}-{profile}-c{concurrency}-r{repeat}"
        if list(output.glob("*/report.json")):
            print(f"SKIP {output.name}", flush=True)
            continue
        output.mkdir(exist_ok=True)
        command = [
            sys.executable,
            "-X",
            "utf8",
            str(args.source.resolve() / "tools/run_docker_load.py"),
            "--dataset",
            str(args.dataset.resolve()),
            "--profile",
            profile,
            "--concurrency",
            str(concurrency),
            "--duration",
            "60",
            "--repetitions",
            "1",
            "--rps",
            "8" if concurrency == 40 else "0",
            "--warmup-sessions",
            "3",
            "--timeout",
            "120",
            "--seed",
            "20261202",
            "--live-interval",
            "10",
            "--base-url",
            args.base_url,
            "--output",
            str(output),
            "--compose-project",
            args.project,
            "--gliner",
        ]
        (output / "command.json").write_text(
            json.dumps(command, indent=2), encoding="utf-8"
        )
        print(f"START {index}/{len(matrix)} {output.name}", flush=True)
        stopped = threading.Event()
        sampler = threading.Thread(
            target=sample_resources,
            args=(
                args.source.resolve(),
                args.project,
                output / "resources.jsonl",
                stopped,
            ),
            daemon=True,
        )
        sampler.start()
        try:
            with (output / "generator.log").open("w", encoding="utf-8") as log:
                result = subprocess.run(
                    command,
                    cwd=args.source.resolve(),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
        finally:
            stopped.set()
            sampler.join(timeout=25)
        if result.returncode:
            raise RuntimeError(f"Load generator failed: {output / 'generator.log'}")
        reports = summarize(args.output, args.source)
        row = next(row for row in reports if row["run"].startswith(output.name + "/"))
        print(
            json.dumps(
                {key: row[key] for key in ("run", "rps", "latency", "errors")},
                ensure_ascii=False,
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()

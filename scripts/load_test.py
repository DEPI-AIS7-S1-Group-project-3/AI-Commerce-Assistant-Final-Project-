"""A load-test baseline for the read endpoints, with no model calls.

    uv run python -m scripts.load_test                        # 200 requests, 10 at a time
    uv run python -m scripts.load_test --requests 1000 --concurrency 20 --out docs/load-baseline.md

It sends GET requests to the public read endpoints and prints latency percentiles, the
throughput and the errors. Paths under /assistant are refused: each chat request calls a model,
and a load test would spend the free-tier quota.
"""

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import httpx

from scripts.evaluation_report import percentile

DEFAULT_PATHS = ("/health", "/policies", "/catalog/categories", "/catalog/brands", "/products")


@dataclass(frozen=True)
class Sample:
    path: str
    status: int | None  # None when the request itself failed (timeout, refused connection)
    seconds: float


def check_paths(paths: list[str]) -> None:
    for path in paths:
        if not path.startswith("/") or path.startswith("/assistant"):
            raise ValueError(f"{path!r} is not allowed: chat paths call a model")


def summarize(samples: list[Sample], elapsed: float) -> dict[str, float | int]:
    """Counts, latency percentiles in seconds, and requests per second."""
    done = [s.seconds for s in samples if s.status is not None]
    ok = [s.seconds for s in samples if s.status is not None and 200 <= s.status < 300]
    return {
        "requests": len(samples),
        "ok": len(ok),
        "errors": len(samples) - len(ok),
        "p50": percentile(done, 50) or 0.0,
        "p95": percentile(done, 95) or 0.0,
        "p99": percentile(done, 99) or 0.0,
        "rps": len(samples) / elapsed if elapsed > 0 else 0.0,
    }


def run(base_url: str, paths: list[str], requests: int, concurrency: int) -> list[Sample]:
    check_paths(paths)
    plan = [paths[i % len(paths)] for i in range(requests)]

    def one(client: httpx.Client, path: str) -> Sample:
        started = time.perf_counter()
        try:
            status: int | None = client.get(path).status_code
        except httpx.HTTPError:
            status = None
        return Sample(path, status, time.perf_counter() - started)

    with httpx.Client(base_url=base_url, timeout=30) as client:
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            return list(pool.map(lambda p: one(client, p), plan))


def render(base_url: str, summary: dict[str, float | int], concurrency: int) -> str:
    return "\n".join(
        [
            "# Load-test baseline",
            "",
            f"Target `{base_url}`, {summary['requests']} requests at {concurrency} at a time. "
            "Read endpoints only, no model calls.",
            "",
            "| Requests | OK | Errors | p50 | p95 | p99 | Requests/s |",
            "|---|---|---|---|---|---|---|",
            f"| {summary['requests']} | {summary['ok']} | {summary['errors']} | "
            f"{summary['p50'] * 1000:.0f} ms | {summary['p95'] * 1000:.0f} ms | "
            f"{summary['p99'] * 1000:.0f} ms | {summary['rps']:.1f} |",
            "",
            "A baseline on one machine with one app container. Compare later runs against it on "
            "the same machine only.",
            "",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--paths", nargs="+", default=list(DEFAULT_PATHS))
    parser.add_argument("--out", type=Path, help="also write the table to this markdown file")
    args = parser.parse_args(argv)

    started = time.perf_counter()
    try:
        samples = run(args.base_url, args.paths, args.requests, args.concurrency)
    except ValueError as e:
        print(e)
        return 2
    summary = summarize(samples, time.perf_counter() - started)
    text = render(args.base_url, summary, args.concurrency)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8", newline="\n")
    return 0 if summary["errors"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

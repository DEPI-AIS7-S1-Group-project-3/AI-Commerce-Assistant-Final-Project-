"""Load tests: the read endpoints (no model calls), or the chat route when asked for.

    uv run python -m scripts.load_test                        # 200 requests, 10 at a time
    uv run python -m scripts.load_test --requests 1000 --concurrency 20 --out docs/load-baseline.md
    uv run python -m scripts.load_test --chat --requests 50 --concurrency 5

The read test sends GET requests to the public read endpoints and prints latency percentiles,
the throughput and the errors. Paths under /assistant are refused there.

``--chat`` posts customer questions to /assistant/chat instead. Every chat calls a model and
costs money, so it runs only with that flag and at most MAX_CHATS per run. The app's chat rate
limit (ASSISTANT_RATE_LIMIT_PER_MINUTE) answers 429 to a load test: run it against an app
started with the limit off. Status codes are counted one by one, so 429 (rate limit) and 503
(every model provider failed) show up as themselves.
"""

import argparse
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import httpx

from scripts.evaluation_report import percentile

DEFAULT_PATHS = ("/health", "/policies", "/categories", "/brands", "/products")
CHAT_PATH = "/assistant/chat"
MAX_CHATS = 200  # a cap on what one --chat run can spend
# What customers ask, across the agents: shopping, policies, greetings, and mixed requests.
CHAT_MESSAGES = (
    "عايز موبايل في حدود 15000 جنيه",
    "سياسة الإرجاع ايه؟",
    "الشحن بكام؟",
    "الضمان كام سنة؟",
    "what is your return policy?",
    "بدور على سماعة ميزانيتي 2000",
    "اهلا",
    "ايه أرخص لابتوب عندكم؟",
    "هل اقدر الغي الطلب بعد الشحن؟",
    "عايز موبايل وكمان اعرف سياسة الإرجاع",
)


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


def run_chat(
    base_url: str, messages: tuple[str, ...], requests: int, concurrency: int
) -> list[Sample]:
    """POST ``requests`` chat messages, cycling through ``messages``; each one is a new chat."""
    if not 1 <= requests <= MAX_CHATS:
        raise ValueError(f"--chat sends 1 to {MAX_CHATS} chats per run, not {requests}")
    plan = [messages[i % len(messages)] for i in range(requests)]

    def one(client: httpx.Client, message: str) -> Sample:
        started = time.perf_counter()
        try:
            status: int | None = client.post(CHAT_PATH, json={"message": message}).status_code
        except httpx.HTTPError:
            status = None
        return Sample(CHAT_PATH, status, time.perf_counter() - started)

    with httpx.Client(base_url=base_url, timeout=120) as client:
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            return list(pool.map(lambda m: one(client, m), plan))


def statuses(samples: list[Sample]) -> str:
    """``200 x48, 503 x2``; a failed connection is ``no answer``."""
    counts = Counter("no answer" if s.status is None else str(s.status) for s in samples)
    return ", ".join(f"{k} x{n}" for k, n in sorted(counts.items()))


def render_chat(
    base_url: str, summary: dict[str, float | int], concurrency: int, samples: list[Sample]
) -> str:
    return "\n".join(
        [
            "# Chat load test",
            "",
            f"Target `{base_url}{CHAT_PATH}`, {summary['requests']} chats at {concurrency} at a "
            f"time, cycling through {len(CHAT_MESSAGES)} customer questions. Every chat calls "
            "the model.",
            "",
            "| Chats | OK | Errors | p50 | p95 | p99 | Chats/s | Status codes |",
            "|---|---|---|---|---|---|---|---|",
            f"| {summary['requests']} | {summary['ok']} | {summary['errors']} | "
            f"{summary['p50']:.2f} s | {summary['p95']:.2f} s | {summary['p99']:.2f} s | "
            f"{summary['rps']:.2f} | {statuses(samples)} |",
            "",
        ]
    )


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
    parser.add_argument(
        "--chat",
        action="store_true",
        help=f"load-test {CHAT_PATH} instead: calls the model on every request (costs money)",
    )
    args = parser.parse_args(argv)

    started = time.perf_counter()
    try:
        if args.chat:
            samples = run_chat(args.base_url, CHAT_MESSAGES, args.requests, args.concurrency)
        else:
            samples = run(args.base_url, args.paths, args.requests, args.concurrency)
    except ValueError as e:
        print(e)
        return 2
    summary = summarize(samples, time.perf_counter() - started)
    if args.chat:
        text = render_chat(args.base_url, summary, args.concurrency, samples)
    else:
        text = render(args.base_url, summary, args.concurrency)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8", newline="\n")
    return 0 if summary["errors"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

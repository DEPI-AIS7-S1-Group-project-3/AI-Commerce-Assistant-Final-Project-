# Load-test baseline

Target `http://127.0.0.1:8000`, 500 requests at 10 at a time. Read endpoints only, no model calls.

| Requests | OK | Errors | p50 | p95 | p99 | Requests/s |
|---|---|---|---|---|---|---|
| 500 | 500 | 0 | 65 ms | 124 ms | 270 ms | 108.7 |

A baseline on one machine with one app container. Compare later runs against it on the same machine only.

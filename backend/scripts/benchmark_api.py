"""Measure local recommendation and map requests with bounded concurrency."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from math import ceil
from statistics import median
from time import perf_counter
from urllib.request import Request, urlopen


def measure(url: str, payload: bytes | None, requests: int, workers: int) -> None:
    def send(_):
        start = perf_counter()
        request = Request(url, data=payload, headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=8) as response:
            response.read()
        return (perf_counter() - start) * 1000

    send(0)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        elapsed = sorted(pool.map(send, range(requests)))
    p95 = elapsed[ceil(len(elapsed) * 0.95) - 1]
    print(f"{url}: n={requests}, concurrency={workers}, p50={median(elapsed):.1f} ms, p95={p95:.1f} ms")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--workers", type=int, default=10)
    args = parser.parse_args()
    if not 1 <= args.requests <= 1000 or not 1 <= args.workers <= 30:
        parser.error("requests must be 1–1000 and workers must be 1–30")
    base = args.url.rstrip("/")
    payload = {
        "region": "武汉东湖", "mode": "light", "days": 3,
        "date": date.today().isoformat(), "unit": "km", "limit": 10,
    }
    measure(base + "/api/recommendations", json.dumps(payload).encode(), args.requests, args.workers)
    measure(base + "/api/routes/east-lake-lingbo-forest/map", None, args.requests, args.workers)


if __name__ == "__main__":
    main()

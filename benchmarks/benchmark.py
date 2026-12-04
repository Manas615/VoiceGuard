import json
import os
import time
import urllib.request

BASE = os.getenv("VOICEGUARD_BENCHMARK_URL", "http://127.0.0.1:8000")


def request(path):
    with urllib.request.urlopen(BASE + path, timeout=4) as response:
        return json.load(response)


if __name__ == "__main__":
    latencies = []
    for _ in range(100):
        start = time.perf_counter()
        request("/health")
        latencies.append((time.perf_counter() - start) * 1000)
    latencies.sort()
    print(
        {
            "requests": len(latencies),
            "p50_ms": round(latencies[49], 3),
            "p95_ms": round(latencies[94], 3),
            "p99_ms": round(latencies[98], 3),
            "method": "100 sequential /health requests; local HTTP; measured at execution",
        }
    )

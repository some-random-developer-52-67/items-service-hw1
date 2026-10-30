import json
import os
import signal
import sys
from collections import Counter
from threading import Event, Thread
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


START_RPS = 5
TARGET_RPS = 30
RAMP_SECONDS = 120
LOG_INTERVAL_SECONDS = 30
ERRORS = {
    20: ("POST", "/items", {"name": ""}),
    40: ("GET", "/items/-1", None),
    60: ("PUT", "/items/-1", {"name": "missing"}),
    0: ("PUT", "/items/-1", {"name": ""}),
}


class ReplicaLoad:
    def __init__(self, base_url):
        self.base_url = base_url
        self.item_id = None

    def request(self, method, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        request = Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=2) as response:
                return response.status, response.read()
        except HTTPError as error:
            error.close()
            return error.code, None

    def send(self, request_number):
        # Four deliberately invalid requests in each group of eighty per replica.
        error = ERRORS.get(request_number % 80)
        if error is not None:
            return self.request(*error)[0]

        if self.item_id is None or request_number % 10 == 1:
            status, body = self.request("POST", "/items", {"name": "load item"})
            if status == 201:
                item_id = json.loads(body)["id"]
                if type(item_id) is not int or item_id <= 0:
                    raise ValueError("Invalid item ID")
                self.item_id = item_id
            return status

        path = f"/items/{self.item_id}"
        if request_number % 2 == 0:
            status, _ = self.request("GET", path)
        else:
            status, _ = self.request("PUT", path, {"name": "updated load item"})
        if status == 404:
            self.item_id = None
        return status


def run_replica(replica, replica_count, start, stop):
    next_request = start
    next_log = start + LOG_INTERVAL_SECONDS
    outcomes = Counter()
    request_number = 0

    while not stop.wait(max(0, next_request - monotonic())):
        now = monotonic()
        ramp = min((now - start) / RAMP_SECONDS, 1)
        total_rps = START_RPS + (TARGET_RPS - START_RPS) * ramp
        interval = replica_count / total_rps
        next_request += interval
        # Resume from the current time after a delay instead of sending a burst.
        if next_request <= now:
            next_request = now + interval

        request_number += 1
        try:
            outcomes[str(replica.send(request_number))] += 1
        except (OSError, ValueError, KeyError, TypeError):
            outcomes["request_failed"] += 1

        if now >= next_log:
            summary = ", ".join(f"{status}={count}" for status, count in sorted(outcomes.items()))
            print(f"{replica.base_url}: target {total_rps / replica_count:.1f} RPS, {summary}")
            outcomes.clear()
            next_log = now + LOG_INTERVAL_SECONDS


def main():
    urls = [value.strip().rstrip("/") for value in os.environ.get("APP_URLS", "").split(",")]
    try:
        for url in urls:
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.netloc:
                raise ValueError
    except ValueError:
        print("APP_URLS must contain comma-separated HTTP addresses", file=sys.stderr)
        return 1
    if len(urls) != len(set(urls)):
        print("APP_URLS must contain distinct replica addresses", file=sys.stderr)
        return 1

    stop = Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    print(f"Ramping from {START_RPS} to {TARGET_RPS} RPS total across {len(urls)} replicas")
    start = monotonic()
    workers = [Thread(target=run_replica, args=(ReplicaLoad(url), len(urls), start, stop)) for url in urls]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    return 0


if __name__ == "__main__":
    sys.exit(main())

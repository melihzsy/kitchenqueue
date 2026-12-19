"""Generate realistic traffic for KitchenQueue (a busy dinner service).

Uses only the Python standard library, so it runs without installing anything:

    python scripts/traffic.py                  # 3 minutes of normal traffic with some errors
    python scripts/traffic.py --duration 60    # 1 minute
    python scripts/traffic.py --rush --rate 1  # kitchen stops working -> backlog alert

What it does:
  * waiters create orders for random tables (some with lamb_tandir -> slow request)
  * the kitchen moves orders received -> preparing -> ready -> served after a few seconds
  * a few deliberate mistakes: unknown menu items (422), unknown order ids (404),
    invalid status changes (409). The API itself also fails ~5% of orders (503).
"""

import argparse
import json
import random
import threading
import time
import urllib.error
import urllib.request
from collections import Counter

MENU = ["lentil_soup", "adana_kebab", "chicken_wrap", "lamb_tandir", "baklava", "ayran"]
NEXT_STATUS = {"received": "preparing", "preparing": "ready", "ready": "served"}

stats = Counter()
stats_lock = threading.Lock()
active = {}  # order_id -> {"status": ..., "due": monotonic time of next step}
active_lock = threading.Lock()


def call(base, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            code, payload = resp.status, json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as e:
        code, payload = e.code, None
    except urllib.error.URLError as e:
        code, payload = 0, str(e.reason)
    with stats_lock:
        stats[code] += 1
    return code, payload


def waiter(base, stop, rate):
    """Creates orders, and sometimes makes mistakes."""
    while not stop.is_set():
        roll = random.random()
        if roll < 0.06:
            call(base, "POST", "/orders", {"table": random.randint(1, 20), "items": ["pizza"]})  # 422
        elif roll < 0.10:
            call(base, "PATCH", f"/orders/{random.randint(90000, 99999)}/status", {"status": "ready"})  # 404
        else:
            items = random.choices(MENU[:3] + MENU[4:], k=random.randint(1, 4))
            if random.random() < 0.2:
                items.append("lamb_tandir")  # triggers the slow supplier stock check
            code, order = call(base, "POST", "/orders", {"table": random.randint(1, 20), "items": items})
            if code == 201:
                with active_lock:
                    active[order["id"]] = {"status": "received", "due": time.monotonic() + random.uniform(2, 5)}
        time.sleep(random.expovariate(rate))


def kitchen(base, stop):
    """Moves orders forward when their time has come. Keeps working after the
    waiters stop until every open order is served (so no backlog is left behind)."""
    while not stop.is_set() or active:
        now = time.monotonic()
        with active_lock:
            due = [(oid, o["status"]) for oid, o in active.items() if o["due"] <= now]
        for oid, status in due:
            if random.random() < 0.05:  # someone presses the wrong button -> 409
                call(base, "PATCH", f"/orders/{oid}/status", {"status": "served" if status == "received" else "received"})
            if status in ("received", "preparing") and random.random() < 0.04:
                new = "cancelled"
            else:
                new = NEXT_STATUS[status]
            code, _ = call(base, "PATCH", f"/orders/{oid}/status", {"status": new})
            with active_lock:
                if code != 200 or new in ("served", "cancelled"):
                    active.pop(oid, None)
                else:
                    active[oid] = {"status": new, "due": time.monotonic() + random.uniform(3, 8)}
        call(base, "GET", "/orders?status=preparing")
        time.sleep(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--duration", type=int, default=180, help="seconds to run (default 180)")
    parser.add_argument("--waiters", type=int, default=2, help="parallel order creators (default 2)")
    parser.add_argument("--rate", type=float, default=0.3, help="orders per second per waiter (default 0.3)")
    parser.add_argument("--rush", action="store_true", help="kitchen does not process orders -> backlog alert")
    args = parser.parse_args()

    code, _ = call(args.base_url, "GET", "/health")
    if code != 200:
        raise SystemExit(f"KitchenQueue is not reachable at {args.base_url} (status {code}). Is docker compose up?")

    stop = threading.Event()
    threads = [threading.Thread(target=waiter, args=(args.base_url, stop, args.rate), daemon=True)
               for _ in range(args.waiters)]
    if not args.rush:
        threads.append(threading.Thread(target=kitchen, args=(args.base_url, stop), daemon=True))
    for t in threads:
        t.start()

    mode = "RUSH (kitchen stopped)" if args.rush else "normal service"
    print(f"Generating traffic against {args.base_url} for {args.duration}s - {mode}. Ctrl+C to stop early.")
    try:
        end = time.time() + args.duration
        while time.time() < end:
            time.sleep(5)
            with stats_lock:
                summary = ", ".join(f"{k}: {v}" for k, v in sorted(stats.items()))
            print(f"  responses by status -> {summary}")
    except KeyboardInterrupt:
        pass
    stop.set()
    if not args.rush:
        print("Waiters stopped, letting the kitchen finish the open orders...")
        deadline = time.time() + 60
        while active and time.time() < deadline:
            time.sleep(1)
    print("Done.")


if __name__ == "__main__":
    main()

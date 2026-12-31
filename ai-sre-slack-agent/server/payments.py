#!/usr/bin/env python3
"""Send fake payments to the pretend toy shop, at the rate you choose.

    python3 payments.py --rate 2          two a second, until you press Ctrl+C
    python3 payments.py --rate 90/min     ninety a minute
    python3 payments.py --rate 5 --for 60 five a second, for 60 seconds
"""
import argparse, json, random, signal, sys, threading, time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

MAX_RATE = 50        # per second. This is a demo, not a stress test
MAX_WAITING = 400    # payments still waiting for an answer
REPORT_EVERY = 5     # seconds


def rate(text):
    number, _, unit = text.partition("/")
    per = {"": 1, "s": 1, "sec": 1, "m": 60, "min": 60}.get(unit.strip())
    try:
        value = float(number) / per
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError("use a number like 2, 2/s or 90/min")
    if not 0 < value <= MAX_RATE:
        raise argparse.ArgumentTypeError(f"must be above 0 and at most {MAX_RATE} a second")
    return value


def seconds(text):
    value = float(text)
    if not 0 < value < float("inf"):
        raise argparse.ArgumentTypeError("must be above 0")
    return value


parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--rate", type=rate, default="2", help="payments per second, or like 90/min (default 2)")
parser.add_argument("--for", type=seconds, dest="duration", metavar="SECONDS", help="stop after this long")
parser.add_argument("--url", default="http://localhost:8080", help="where the shop is")

lock = threading.Lock()
slots = threading.BoundedSemaphore(MAX_WAITING)
totals = {"sent": 0, "paid": 0, "failed": 0, "unreachable": 0, "skipped": 0}


def add(name):
    with lock:
        totals[name] += 1


def get_toys(url):
    while True:
        try:
            with urlopen(url + "/api/toys", timeout=5) as answer:
                return [toy["id"] for toy in json.load(answer)]
        except OSError:
            print(f"Waiting for the shop at {url} ...", flush=True)
            time.sleep(2)


def pay(url, toys):
    items = {toy: random.randint(1, 2) for toy in random.sample(toys, random.randint(1, 3))}
    order = Request(url + "/checkout", json.dumps({"items": items}).encode(), {"Content-Type": "application/json"})
    try:
        with urlopen(order, timeout=15) as answer:
            answer.read()
        add("paid")
    except HTTPError:
        add("failed")        # the shop answered, but the payment didn't go through
    except OSError:
        add("unreachable")   # the shop didn't answer at all
    finally:
        slots.release()


def report(before, took, label):
    with lock:
        now = dict(totals)
    n = {name: now[name] - before[name] for name in now}
    line = f"{label}  {n['sent'] / took:5.1f}/s  sent {n['sent']}  paid {n['paid']}  failed {n['failed']}"
    line += f"  shop unreachable {n['unreachable']}" if n["unreachable"] else ""
    line += f"  skipped {n['skipped']} (too many waiting)" if n["skipped"] else ""
    print(line, flush=True)
    return now


def main():
    args = parser.parse_args()
    url = args.url.rstrip("/")
    signal.signal(signal.SIGTERM, signal.default_int_handler)   # docker stop = Ctrl+C
    toys = get_toys(url)
    print(f"Sending {args.rate:g} fake payments a second to {url}. Ctrl+C to stop.", flush=True)

    zero = dict(totals)
    seen, start = zero, time.monotonic()
    due, reported = start, start
    end = start + args.duration if args.duration else float("inf")
    try:
        # Each payment has its own due time, so slow answers don't slow the rate down.
        while due < end - 1e-6:
            time.sleep(max(0, due - time.monotonic()))
            if slots.acquire(blocking=False):
                add("sent")
                threading.Thread(target=pay, args=(url, toys), daemon=True).start()
            else:
                add("skipped")
            now = time.monotonic()
            due = max(due + 1 / args.rate, now - 1)   # after a long pause (a sleeping laptop), don't send a flood
            if now - reported >= REPORT_EVERY:
                seen = report(seen, now - reported, time.strftime("%H:%M:%S"))
                reported = now
        time.sleep(max(0, end - time.monotonic()))
    except KeyboardInterrupt:
        print("Stopping. Waiting for the last payments...", flush=True)
    took = time.monotonic() - start
    give_up = time.monotonic() + 15
    while time.monotonic() < give_up:   # let the last payments finish
        with lock:
            if totals["paid"] + totals["failed"] + totals["unreachable"] >= totals["sent"]:
                break
        time.sleep(0.05)
    report(zero, took, "Total   ")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit()

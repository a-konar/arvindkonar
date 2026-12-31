"""Omocha, a tiny pretend toy shop. No real payments.

It sends its numbers out with OpenTelemetry. Without that installed, the shop still works."""
import itertools, json, mimetypes, os, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    from opentelemetry import metrics
    from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.logs import SeverityNumber
    from opentelemetry.sdk.logs import LoggerProvider
    from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
except ImportError:
    metrics = None

HERE = Path(__file__).parent
CONFIG = json.loads(Path(os.environ.get("SHOP_CONFIG", HERE / "config.json")).read_text())
TIMEOUT_MS = CONFIG["payment_timeout_ms"]
SLOW_FILE = "/tmp/payments-slow"   # if this exists, the pretend payment company is slow

TOYS = json.loads((HERE / "toys.json").read_text())
PRICES = {toy["id"]: toy["price"] for toy in TOYS}
NAMES = {toy["id"]: toy["name"] for toy in TOYS}
PAGES = {"/" + p.relative_to(HERE / "web").as_posix(): p.read_bytes()
         for p in (HERE / "web").rglob("*") if p.is_file()}
PAGES["/"] = PAGES["/index.html"]

order_numbers = itertools.count(1001)
lock = threading.Lock()


log_sender = None   # sends the same lines to Grafana, when OpenTelemetry is on
if metrics and os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
    provider = LoggerProvider()
    provider.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter()))
    log_sender = provider.get_logger("shop")


def log(message, level="INFO"):
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), level, message, flush=True)
    if log_sender:
        log_sender.emit(timestamp=time.time_ns(), severity_text=level,
                        severity_number=getattr(SeverityNumber, level), body=message)


class Numbers:
    """What we count. Where it goes is set by OTEL_EXPORTER_OTLP_ENDPOINT."""

    def __init__(self):
        self.on = bool(metrics and os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"))
        if not self.on:
            return
        metrics.set_meter_provider(MeterProvider([PeriodicExportingMetricReader(OTLPMetricExporter())]))
        meter = metrics.get_meter("shop")
        self.checkouts = meter.create_counter("shop.checkouts", description="Checkouts, paid or failed")
        self.sales = meter.create_counter("shop.sales", unit="{yen}", description="Pretend yen taken")
        self.failed_sales = meter.create_counter(
            "shop.sales.failed", unit="{yen}", description="Pretend yen in orders that couldn't be paid")
        self.toys = meter.create_counter("shop.toys.sold", description="Toys sold")
        self.seconds = meter.create_histogram(
            "shop.payment.duration", unit="s", description="How long we waited for the payment company",
            explicit_bucket_boundaries_advisory=[.03, .06, .1, .15, .2, .25, .3, .5, 1, 1.5, 2, 2.5, 5])
        for result in ("ok", "error"):   # start at zero, so the first failure shows up
            self.checkouts.add(0, {"result": result})
        self.failed_sales.add(0)

    def checkout(self, paid, took, items, total):
        if not self.on:
            return
        self.checkouts.add(1, {"result": "ok" if paid else "error"})
        self.seconds.record(took)
        if paid:
            self.sales.add(total)
            for toy, n in items.items():
                self.toys.add(n, {"toy": NAMES[toy]})
        else:
            self.failed_sales.add(total)


numbers = Numbers()


def take_payment():
    needs_ms = 5000 if os.path.exists(SLOW_FILE) else 200
    time.sleep(min(needs_ms, TIMEOUT_MS) / 1000)
    return needs_ms <= TIMEOUT_MS


def add_up(order):
    """The total in yen, or None if the order makes no sense."""
    items = order.get("items") if isinstance(order, dict) else None
    if not isinstance(items, dict) or not items:
        return None
    if any(toy not in PRICES or type(n) is not int or not 1 <= n <= 20 for toy, n in items.items()):
        return None
    return sum(PRICES[toy] * n for toy, n in items.items())


class Shop(BaseHTTPRequestHandler):
    timeout = 15

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/toys":
            return self.reply_json(200, TOYS)
        if path in PAGES:
            kind = mimetypes.guess_type(path)[0] or "text/html"
            return self.reply(200, PAGES[path], kind + ("" if "svg" in kind else "; charset=utf-8"))
        self.reply_json(404, {"error": "There's nothing here."})

    def do_POST(self):
        if self.path != "/checkout":
            return self.reply_json(404, {"error": "There's nothing here."})
        try:
            size = int(self.headers.get("Content-Length", 0))
            order = json.loads(self.rfile.read(size)) if 0 < size <= 10_000 else None
            total = add_up(order)
        except ValueError:
            total = None
        if total is None:
            return self.reply_json(400, {"error": "That order doesn't look right."})

        started = time.monotonic()
        paid = take_payment()
        numbers.checkout(paid, time.monotonic() - started, order["items"], total)
        if paid:
            with lock:
                number = next(order_numbers)
            return self.reply_json(200, {"order": number, "total": total})
        log(f"checkout failed: no answer from payment company within {TIMEOUT_MS} ms", "ERROR")
        self.reply_json(500, {"error": "The payment didn't go through."})

    def reply_json(self, code, data):
        self.reply(code, json.dumps(data, ensure_ascii=False), "application/json; charset=utf-8")

    def reply(self, code, body, kind):
        body = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass   # the customer left

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    request_queue_size = 128   # room for a burst of customers


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    log(f"shop started on port {port}, payment timeout {TIMEOUT_MS} ms, "
        f"metrics {'on' if numbers.on else 'off'}")
    Server(("", port), Shop).serve_forever()

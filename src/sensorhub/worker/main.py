"""Worker process: evaluates events and delivers notifications.

Run with ``python -m sensorhub.worker.main``. Any number of workers can run in
parallel; they coordinate through PostgreSQL row locks (SKIP LOCKED) and leases.
"""

import logging
import os
import signal
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import FrameType

import httpx
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from sensorhub import __version__, db
from sensorhub.config import Settings, get_settings
from sensorhub.logs import setup_logging
from sensorhub.metrics import BUILD_INFO, QUEUE_DEPTH, QUEUE_OLDEST_AGE, WORKER_HEARTBEAT
from sensorhub.models import Delivery, DeliveryStatus, Event
from sensorhub.worker.delivery import ClaimedDelivery, claim_due, record_result, send
from sensorhub.worker.evaluation import process_pending_events

log = logging.getLogger("sensorhub.worker")


@dataclass
class LoopResult:
    events: int
    deliveries: int


class Worker:
    def __init__(self, settings: Settings, client: httpx.Client, worker_id: str | None = None):
        self.settings = settings
        self.client = client
        self.worker_id = worker_id or f"{socket.gethostname()}-{os.getpid()}"
        self.pool = ThreadPoolExecutor(
            max_workers=settings.worker_concurrency, thread_name_prefix="deliver"
        )
        self.last_loop = time.time()

    def _deliver_one(self, item: ClaimedDelivery) -> None:
        result = send(self.client, item, self.settings)
        with db.new_session() as session:
            record_result(session, item, result, self.worker_id, self.settings)

    def run_once(self) -> LoopResult:
        """One iteration: evaluate a batch of events, then deliver a batch."""
        with db.new_session() as session:
            evaluated = process_pending_events(session, self.settings.worker_batch_size)
        with db.new_session() as session:
            claimed = claim_due(session, self.worker_id, self.settings)
        # list() propagates exceptions raised in the delivery threads.
        list(self.pool.map(self._deliver_one, claimed))
        self.last_loop = time.time()
        WORKER_HEARTBEAT.set(self.last_loop)
        return LoopResult(evaluated.events, len(claimed))

    def update_queue_stats(self) -> None:
        with db.new_session() as session:
            now = session.scalar(select(func.now()))
            counts = {
                status: count
                for status, count in session.execute(
                    select(Delivery.status, func.count()).group_by(Delivery.status)
                )
            }
            for status in DeliveryStatus:
                QUEUE_DEPTH.labels("deliveries", status.value).set(counts.get(status, 0))
            unprocessed = session.scalar(
                select(func.count()).select_from(Event).where(Event.processed_at.is_(None))
            )
            QUEUE_DEPTH.labels("events", "unprocessed").set(unprocessed or 0)

            oldest_event = session.scalar(
                select(func.min(Event.received_at)).where(Event.processed_at.is_(None))
            )
            oldest_delivery = session.scalar(
                select(func.min(Delivery.event_received_at)).where(
                    Delivery.status.in_(
                        [
                            DeliveryStatus.pending,
                            DeliveryStatus.retrying,
                            DeliveryStatus.in_progress,
                        ]
                    )
                )
            )
            assert now is not None
            QUEUE_OLDEST_AGE.labels("events").set(
                (now - oldest_event).total_seconds() if oldest_event else 0
            )
            QUEUE_OLDEST_AGE.labels("deliveries").set(
                (now - oldest_delivery).total_seconds() if oldest_delivery else 0
            )

    def is_healthy(self) -> bool:
        max_age = max(30.0, self.settings.worker_poll_interval_seconds * 10)
        return time.time() - self.last_loop < max_age

    def run_forever(self, stop: threading.Event) -> None:
        last_stats = 0.0
        db_backoff = 1.0
        while not stop.is_set():
            try:
                result = self.run_once()
                if time.time() - last_stats > self.settings.worker_stats_interval_seconds:
                    self.update_queue_stats()
                    last_stats = time.time()
                db_backoff = 1.0
            except OperationalError:
                # Database unreachable: keep the process alive and retry, so the
                # worker recovers by itself once the database is back.
                log.error("database unavailable, retrying", extra={"retry_in_s": db_backoff})
                self.last_loop = time.time()  # the loop itself is not stuck
                stop.wait(db_backoff)
                db_backoff = min(db_backoff * 2, 30.0)
                continue
            except Exception:
                log.exception("unexpected error in worker loop")
                stop.wait(self.settings.worker_poll_interval_seconds)
                continue
            if result.events == 0 and result.deliveries == 0:
                stop.wait(self.settings.worker_poll_interval_seconds)
        self.pool.shutdown(wait=True)
        log.info("worker stopped")


def _serve_ops(worker: Worker, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/metrics":
                body, ctype, code = generate_latest(), CONTENT_TYPE_LATEST, 200
            elif self.path == "/healthz":
                healthy = worker.is_healthy()
                body = b"ok" if healthy else b"stuck"
                ctype, code = "text/plain", 200 if healthy else 503
            else:
                body, ctype, code = b"not found", "text/plain", 404
            self.send_response(code)
            self.send_header("content-type", ctype)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # silence access log
            pass

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)  # noqa: S104 - container port
    threading.Thread(target=server.serve_forever, daemon=True, name="ops-http").start()
    return server


def main() -> None:
    settings = get_settings()
    setup_logging("worker", settings.log_level)
    db.init_engine(settings.database_url, pool_size=settings.worker_concurrency + 2)
    BUILD_INFO.labels(__version__, "worker").set(1)

    stop = threading.Event()

    def _on_signal(signum: int, _frame: FrameType | None) -> None:
        log.info("shutdown requested", extra={"signal": signal.Signals(signum).name})
        stop.set()

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    with httpx.Client(follow_redirects=False) as client:
        worker = Worker(settings, client)
        server = _serve_ops(worker, settings.worker_metrics_port)
        log.info(
            "worker started",
            extra={
                "worker_id": worker.worker_id,
                "version": __version__,
                "environment": settings.environment,
            },
        )
        worker.run_forever(stop)
        server.shutdown()


if __name__ == "__main__":
    main()

import queue
import threading
from typing import Any, Callable, Optional
from apscheduler.schedulers.background import BackgroundScheduler
from core.logger import get_logger

logger = get_logger("services.scheduler_service")


class SchedulerService:
    """APScheduler + single-queue background worker (keeps MT5 CPU/RAM safe)."""

    def __init__(self) -> None:
        self._scheduler: Optional[BackgroundScheduler] = None
        self._task_queue: "queue.Queue[tuple[Callable[..., Any], tuple, dict]]" = queue.Queue()
        self._worker_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                fn, args, kwargs = self._task_queue.get(timeout=1.0)
            except queue.Empty:
                continue
            try:
                fn(*args, **kwargs)
            except Exception as exc:
                logger.exception("Queued worker task error: %s", exc)
            finally:
                self._task_queue.task_done()

    def submit_task(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        self._task_queue.put((fn, args, kwargs))

    def start(self) -> None:
        if self._scheduler and self._scheduler.running:
            return
        self._stop_event.clear()
        self._scheduler = BackgroundScheduler(timezone="Asia/Dhaka")
        self._scheduler.start()
        if not self._worker_thread or not self._worker_thread.is_alive():
            self._worker_thread = threading.Thread(target=self._worker_loop, daemon=True, name="ponnostack-worker")
            self._worker_thread.start()
        logger.info("APScheduler & serial worker started (timezone=Asia/Dhaka)")

    def stop(self) -> None:
        self._stop_event.set()
        if self._scheduler and self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("APScheduler stopped")
        self._scheduler = None


scheduler_service = SchedulerService()

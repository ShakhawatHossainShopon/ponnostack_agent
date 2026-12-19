from typing import Optional
from apscheduler.schedulers.background import BackgroundScheduler
from core.logger import get_logger

logger = get_logger("services.scheduler_service")


class SchedulerService:
    """APScheduler skeleton for future department cron/interval jobs."""

    def __init__(self) -> None:
        self._scheduler: Optional[BackgroundScheduler] = None

    def start(self) -> None:
        if self._scheduler and self._scheduler.running:
            return
        self._scheduler = BackgroundScheduler(timezone="Asia/Dhaka")
        self._scheduler.start()
        logger.info("APScheduler skeleton started (timezone=Asia/Dhaka)")

    def stop(self) -> None:
        if self._scheduler and self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("APScheduler skeleton stopped")
        self._scheduler = None


scheduler_service = SchedulerService()

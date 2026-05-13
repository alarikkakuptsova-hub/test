import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class JobQueueStatus:
    state: str
    queued: int
    processing: bool
    estimate_minutes: int


class JobQueue:
    def __init__(self, estimate_minutes_per_job: int = 5) -> None:
        self.lock = asyncio.Lock()
        self._queued = 0
        self._processing = False
        self._estimate_minutes_per_job = estimate_minutes_per_job

    @property
    def queued(self) -> int:
        return self._queued

    @property
    def processing(self) -> bool:
        return self._processing

    def status_for_next_job(self) -> JobQueueStatus:
        if self._processing or self._queued:
            position = self._queued + 1
            return JobQueueStatus(
                state="queued",
                queued=self._queued,
                processing=self._processing,
                estimate_minutes=max(1, position * self._estimate_minutes_per_job),
            )
        return JobQueueStatus(
            state="processing",
            queued=0,
            processing=False,
            estimate_minutes=self._estimate_minutes_per_job,
        )

    @asynccontextmanager
    async def job(self):
        self._queued += 1
        state = "queued"
        try:
            async with self.lock:
                self._queued -= 1
                self._processing = True
                state = "processing"
                try:
                    yield JobQueueStatus(
                        state=state,
                        queued=self._queued,
                        processing=True,
                        estimate_minutes=self._estimate_minutes_per_job,
                    )
                    state = "done"
                except asyncio.CancelledError:
                    state = "cancelled"
                    raise
                except Exception:
                    state = "failed"
                    raise
                finally:
                    self._processing = False
        finally:
            if state == "queued":
                self._queued = max(0, self._queued - 1)


stt_llm_queue = JobQueue()
stt_llm_lock = stt_llm_queue.lock
excel_lock = asyncio.Lock()

_intake_start_locks: dict[int, asyncio.Lock] = {}


def intake_start_lock(user_id: int) -> asyncio.Lock:
    if user_id not in _intake_start_locks:
        _intake_start_locks[user_id] = asyncio.Lock()
    return _intake_start_locks[user_id]

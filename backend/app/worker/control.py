"""Cooperative cancellation and deadline control for ResolveQ investigations.

Reused from TestQ backend/app/worker/control.py with minimal naming adaptation.
"""
import asyncio
import threading
import time


class InvestigationCancelled(Exception):
    pass


class InvestigationDeadlineExceeded(TimeoutError):
    pass


class RunControl:
    def __init__(self, timeout: float):
        self.cancel_event = threading.Event()
        self.deadline = time.monotonic() + timeout
        self.done = asyncio.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def check(self) -> None:
        if self.cancel_event.is_set():
            raise InvestigationCancelled("Cancellation requested")
        if time.monotonic() >= self.deadline:
            raise InvestigationDeadlineExceeded("Investigation deadline exceeded")

    @property
    def remaining(self) -> float:
        self.check()
        return max(0.01, self.deadline - time.monotonic())


controls: dict[str, RunControl] = {}

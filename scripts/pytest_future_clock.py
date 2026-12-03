"""Pytest plugin: run the tests as if today were FUTURE_CLOCK_DAYS later.

A fixture with a hard-coded date (an offer deadline, a start month...) then
fails here weeks before it would fail the real gate and block every collection.
"""
import os
from datetime import datetime, timedelta, timezone

import time_machine

_travel = None


def pytest_configure(config):
    global _travel
    days = int(os.environ.get("FUTURE_CLOCK_DAYS", "30"))
    _travel = time_machine.travel(datetime.now(timezone.utc) + timedelta(days=days), tick=True)
    _travel.start()


def pytest_unconfigure(config):
    if _travel is not None:
        _travel.stop()

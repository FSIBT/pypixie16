"""Hand list mode events from worker threads to the GUI thread.

The live data reader decodes events in its own thread and calls its
callbacks there. Widgets must only be touched from the GUI thread, and
emitting one queued signal per event floods the Qt event queue at high
rates. EventBridge collects events in a bounded, thread-safe queue and
posts at most one wake-up to the GUI thread at a time; the GUI thread
then drains the queue in chunks. When the GUI falls behind, the oldest
events are dropped (and counted) instead of letting the queue grow
without bound.
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Callable, Iterable

from PyQt6.QtCore import QObject, Qt, pyqtSignal

from .hits import hits_from_table

logger = logging.getLogger(__name__)


class EventBridge(QObject):
    """Thread-safe event queue drained by ``handler`` on the GUI thread.

    Create it on the GUI thread. ``put``/``put_many`` may be called from
    any thread. Events are only accepted between ``start()`` and
    ``stop()``; ``stop()`` also discards everything still queued.
    """

    _wakeup = pyqtSignal()

    def __init__(
        self,
        handler: Callable[[object], None],
        max_pending: int = 50_000,
        max_per_drain: int = 5_000,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._handler = handler
        self._max_pending = max_pending
        self._max_per_drain = max_per_drain
        self._lock = threading.Lock()
        self._pending: deque = deque()
        self._notified = False
        self._accepting = False
        self.dropped = 0
        # Always queued, also when emitted from the GUI thread, so a long
        # backlog is drained in chunks with the event loop running between
        self._wakeup.connect(self._drain, Qt.ConnectionType.QueuedConnection)

    def start(self):
        with self._lock:
            self._pending.clear()
            self._accepting = True
            self.dropped = 0

    def stop(self):
        with self._lock:
            self._accepting = False
            self._pending.clear()

    @property
    def pending(self) -> int:
        with self._lock:
            return len(self._pending)

    def put(self, event):
        self.put_many((event,))

    def put_table(self, table):
        """Queue the events of a table (pyarrow.Table) as Hit records."""
        if len(table):
            self.put_many(hits_from_table(table))

    def put_many(self, events: Iterable):
        with self._lock:
            if not self._accepting:
                return
            self._pending.extend(events)
            overflow = len(self._pending) - self._max_pending
            for _ in range(overflow):
                self._pending.popleft()
            if overflow > 0:
                self.dropped += overflow
            if self._notified or not self._pending:
                return
            self._notified = True
        self._wakeup.emit()

    def _drain(self):
        with self._lock:
            n = min(len(self._pending), self._max_per_drain)
            batch = [self._pending.popleft() for _ in range(n)]
            more = bool(self._pending)
            self._notified = more

        for event in batch:
            try:
                self._handler(event)
            except Exception as e:  # keep draining on a bad event
                logger.error(f"Error processing event: {e}")

        if more:
            self._wakeup.emit()

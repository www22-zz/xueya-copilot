"""Bounded in-process query-vector cache with single-flight and TTL.

Only successful validated query vectors are stored; errors and cancellations
are not cached. Keys include scope, actual sent text, full identity and a
preprocessing version; no semantic approximation. Cache hits happen before
any API permit is acquired.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
import math
import time

CACHE_VERSION = "embed-query-v1"


class EmbeddingQueryCache:
    def __init__(self, *, ttl=600.0, max_entries=128, dimension=None):
        self.ttl = float(ttl)
        self.max_entries = int(max_entries)
        self.dimension = dimension
        self._entries = OrderedDict()
        self._flights = {}
        self._waiters = {}
        self._hits = self._misses = self._evictions = self._errors = 0

    def stats(self):
        return {"entries": len(self._entries), "hits": self._hits, "misses": self._misses,
                "flights": len(self._flights), "evictions": self._evictions,
                "errors": self._errors, "ttl": self.ttl, "max_entries": self.max_entries}

    @staticmethod
    def key(identity, scope, text):
        from .common import digest
        return digest({"version": CACHE_VERSION, "identity": identity,
                       "user": getattr(scope, "user_id", None),
                       "course": getattr(scope, "course_id", None),
                       "text": text}, canonical=True)

    def clear(self, scope=None):
        if scope is None:
            self._entries.clear()
            return
        for key in [k for k, v in self._entries.items() if v[2] == scope]:
            self._entries.pop(key, None)

    def _get(self, key):
        row = self._entries.get(key)
        if row is None:
            return None
        expires, value, _ = row
        if expires <= time.monotonic():
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        return [float(x) for x in value]

    def _put(self, key, value, scope):
        if not isinstance(value, list) or not value:
            return False
        if self.dimension is not None and len(value) != self.dimension:
            return False
        if not all(type(x) in (int, float) and math.isfinite(float(x)) for x in value):
            return False
        self._entries[key] = (time.monotonic() + self.ttl, tuple(float(x) for x in value), scope)
        self._entries.move_to_end(key)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)
            self._evictions += 1
        return True

    async def get_or_compute(self, key, scope, compute):
        hit = self._get(key)
        if hit is not None:
            self._hits += 1
            from .qa_latency import current_timing
            timing = current_timing.get()
            if timing is not None:
                timing.query_cache_hits += 1
            return [hit]
        flight = self._flights.get(key)
        if flight is None:
            self._misses += 1
            flight = asyncio.ensure_future(compute())
            self._flights[key] = flight

            def done(task, key=key, flight=flight):
                if self._flights.get(key) is flight:
                    self._flights.pop(key, None)
                if task.cancelled():
                    return
                try:
                    value = task.result()
                except BaseException:
                    self._errors += 1
                    return
                if isinstance(value, list) and len(value) == 1:
                    self._put(key, value[0], scope)

            flight.add_done_callback(done)
        self._waiters[flight] = self._waiters.get(flight, 0) + 1
        try:
            result = await asyncio.shield(flight)
        finally:
            remaining = self._waiters[flight] - 1
            if remaining:
                self._waiters[flight] = remaining
            else:
                self._waiters.pop(flight)
                if not flight.done():
                    # Nobody needs this paid call any more. Detach it before
                    # cancelling so a new caller cannot inherit the cancellation.
                    if self._flights.get(key) is flight:
                        self._flights.pop(key, None)
                    flight.cancel()
                    await asyncio.gather(flight, return_exceptions=True)
        if isinstance(result, list) and len(result) == 1:
            return [[float(x) for x in result[0]]]
        return result

"""Bounded CPU/API permits; no local model or GPU resource exists."""
import asyncio
from collections import deque

from .common import AppError, require


class Resources:
    def __init__(self, api_slots=2, cpu_slots=2, reserved_text_slots=0):
        self.active = {"cpu": 0, "api": 0}
        self.limits = {"cpu": cpu_slots, "api": api_slots}
        self.reserved_text_slots = 0
        self._active_nontext = 0
        self.set_reserved_text_slots(reserved_text_slots)
        # Pending acquire_wait futures per resource. Diagnostics only: stats()
        # keeps its existing wire shape for the host bootstrap endpoint.
        self.waiters = {"cpu": deque(), "api": deque()}

    def set_reserved_text_slots(self, count):
        require(type(count) is int and 0 <= count <= self.limits["api"], "INVALID_RESERVED_SLOTS")
        self.reserved_text_slots = count

    def _has_capacity(self, resource, purpose="other"):
        if self.active[resource] >= self.limits[resource]:
            return False
        if resource == "api" and purpose != "text" and self.reserved_text_slots > 0:
            return self._active_nontext < max(0, self.limits["api"] - self.reserved_text_slots)
        return True

    def _slot(self, resource, purpose="other"):
        """Mark one slot busy and return an idempotent release callable."""
        self.active[resource] += 1
        nontext = resource == "api" and purpose != "text"
        if nontext:
            self._active_nontext += 1
        released = False

        def release():
            nonlocal released
            if not released:
                released = True
                self.active[resource] -= 1
                if nontext:
                    self._active_nontext -= 1
                self._wake(resource)
        return release

    def acquire(self, resource, purpose="other"):
        require(resource in self.limits, "RESOURCE_UNSUPPORTED")
        if not self._has_capacity(resource, purpose):
            return None
        return self._slot(resource, purpose)

    def waiting(self, resource):
        """Number of queued acquire_wait callers (internal diagnostics only)."""
        require(resource in self.limits, "RESOURCE_UNSUPPORTED")
        return len(self.waiters[resource])

    def _wake(self, resource):
        """Wake the oldest waiter; the slot itself is only granted on retry."""
        waiters = self.waiters[resource]
        while waiters:
            future = waiters.popleft()
            if not future.done():
                future.set_result(True)
                return

    async def acquire_wait(self, resource, timeout=0, purpose="other"):
        """Take an API/CPU slot now, or queue FIFO-ish for up to timeout seconds.

        ``timeout <= 0`` fails fast with API_BUSY, preserving the legacy
        contract. A timed-out or cancelled waiter is removed from the queue
        before anything is granted, so it can never leak an active slot.
        """
        require(resource in self.limits, "RESOURCE_UNSUPPORTED")
        try:
            timeout = float(timeout)
        except (TypeError, ValueError):
            timeout = 0.0
        if not timeout > 0:  # zero, negative and NaN all mean fail fast
            if not self._has_capacity(resource, purpose):
                raise AppError("API_BUSY")
            return self._slot(resource, purpose)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        waiters = self.waiters[resource]
        while True:
            if self._has_capacity(resource, purpose):
                return self._slot(resource, purpose)
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise AppError("API_BUSY")
            future, expired = loop.create_future(), False

            def on_timeout(future=future):
                nonlocal expired
                expired = True
                future.cancel()

            handle = loop.call_later(remaining, on_timeout)
            waiters.append(future)
            try:
                await future
            except asyncio.CancelledError:
                woken = self._discard(waiters, future)
                if woken and not future.cancelled():
                    # A release already handed us the wakeup; pass it on so the
                    # remaining queue does not stall behind this cancelled task.
                    self._wake(resource)
                if expired:
                    raise AppError("API_BUSY") from None
                raise
            except BaseException:
                self._discard(waiters, future)
                future.cancel()
                raise
            finally:
                handle.cancel()
            # Woken by a release: loop and claim the slot with a synchronous
            # check so a cancelled waiter can never hold a slot it never uses.

    @staticmethod
    def _discard(waiters, future):
        """Remove a pending waiter; True means a release already woke it."""
        try:
            waiters.remove(future)
            return False
        except ValueError:
            return True

    def stats(self):
        return {"active": dict(self.active), "limits": dict(self.limits), "inference": "external-api-only"}

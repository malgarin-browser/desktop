# SPDX-License-Identifier: GPL-3.0-or-later

"""Rail scroll spring, wheel bursts and elastic edge recovery."""

from math import copysign, exp, inf
from time import monotonic
from weakref import proxy

from qutebrowser.qt.core import QElapsedTimer


_SPRING_RATE = 1 / 34.  # Per millisecond.
_RECOIL_RATE = 1 / 48.  # A gentler settle after releasing the edge.
_COAST_MS = 105.  # Release tail of a wheel burst; touchpads supply their own inertia.


class RailMotion:
    """Drive the viewport's frame and release timers, presenting only resolved positions."""

    def __init__(self, view):
        self._view = proxy(view)
        self._clock = QElapsedTimer()
        self.target = self.position = 0.0
        # Logical position/target never leave the scroll range. Only the body
        # gets the resisted edge extension, including its paint and hit geometry.
        self._pull = self._pull_target = self._velocity = 0.
        self.edge_cap = 0.
        self._cancel_coast()
        self.touching = False

    def _move(self, value):
        self.position = max(0., min(value, self._view._limit))
        self._pull = value - self.position
        self._view._present(round(self.position), round(value))

    def _cancel_coast(self):
        self._carry = 0.
        self._last_notch = -inf
        self._last_notch_delta = 0.

    def _resist(self, travel, held=0.):
        cap = self.edge_cap
        return copysign(cap - (cap - held) * exp(-(abs(travel) - held) / (cap * 1.8)), travel)

    def jump(self, value):
        self._cancel_coast()
        self._view._motion.stop()
        self._view._release.stop()
        self.touching = False
        self._pull_target = self._velocity = 0.
        self.target = max(0, min(value, self._view._limit))
        self._move(self.target)

    def cancel_edge(self):
        if self._pull or self._pull_target:
            self.jump(self.position)

    def shift(self, delta):
        # Translate both ends of an in-flight glide, not its speed or timer.
        self.target = max(0, min(self.target + delta, self._view._limit))
        self._move(max(0, min(self.position + delta, self._view._limit)))

    def advance(self):
        # Exact critically damped spring over one frame. Same-direction pulses
        # preserve speed; a stalled window doesn't catch up in a single leap.
        dt = min(32, self._clock.restart())
        if self._carry:
            # Feed a decaying distance into the existing glide, not a second
            # timer or a delayed release impulse. New input can catch it immediately.
            rest = self._carry * exp(-dt / _COAST_MS)
            if abs(rest) < .5:
                rest = 0.
            value = self.target + self._carry - rest
            target = max(0., min(value, self._view._limit))
            if target != value:
                self._pull_target = self._resist(value - target + rest)
                rest = 0.
            self.target, self._carry = target, rest
        target = self.target + self._pull_target
        error = self.position + self._pull - target
        rate = _RECOIL_RATE if self._pull and not self._pull_target else _SPRING_RATE
        slope = self._velocity + rate * error
        decay = exp(-rate * dt)
        remaining = (error + slope * dt) * decay
        if abs(remaining) < .18 or remaining * error <= 0:
            if not self._carry:
                self._view._motion.stop()
            self._velocity = 0.
            self._move(target)
        else:
            self._velocity = (self._velocity - rate * slope * dt) * decay
            self._move(target + remaining)
        if self._pull and self._pull_target and not self.touching and not self._view._release.isActive():
            self._view._release.start()

    def _animate(self):
        distance = (self.target - self.position) + (self._pull_target - self._pull)
        if self._velocity * distance <= 0:
            self._velocity = 0.
        if not distance:
            self._view._motion.stop()
        elif not self._view._motion.isActive():
            self._clock.start()
            self._view._motion.start()

    def release_edge(self):
        if self._pull_target:
            self._view._release.stop()
            self._pull_target = 0.
            self._animate()

    def glide(self, value):
        self._cancel_coast()
        self._view._release.stop()
        self.touching = False
        self._pull_target = 0.
        self.target = max(0, min(value, self._view._limit))
        self._animate()

    def begin_contact(self):
        # A new finger contact catches the presented surface. If the
        # platform reports phases, hold a stationary pull until lift.
        self._cancel_coast()
        self.touching = True
        self._view._release.stop()
        self._view._motion.stop()
        self._velocity = 0.
        self.target, self._pull_target = self.position, self._pull

    def step(self, delta, direct, momentum, notch, body):
        current = self.position + self._pull
        if momentum and (current <= 0 and delta < 0 or current >= self._view._limit and delta > 0):
            # Native inertia has reached its stop. Don't repeatedly kick our
            # recoil with the platform's diminishing tail of outward samples.
            # ScrollMomentum releases any existing extension below.
            return
        base = current if direct else self.target + self._pull_target
        self._carry = 0.
        if direct:
            self._last_notch = -inf
        if (base - current) * delta < 0:
            base = current  # Never pay down the previous direction's queued notches.
        value = base + delta
        if not direct:
            now = monotonic()
            gap, self._last_notch = now - self._last_notch, now
            # A fast spring can finish between detents of the same flick.
            # Detect a burst from the input direction, not unfinished travel.
            burst = gap < .12 and self._last_notch_delta * delta > 0
            self._last_notch_delta = delta
            # Always allow one full detent. Bound queued travel in detents and
            # viewport heights so a faster wheel still reverses on the next frame.
            lead = max(notch, 3 * min(notch, body))
            value = max(current - lead, min(current + lead, value))
            if burst and 0 < value < self._view._limit and not self._pull:
                # Project only the latest cadence; don't stack one flick per tick.
                room = max(0., 4 * body - abs(value - current))
                self._carry = copysign(min(room, 2 * notch, abs(delta) * min(2.4, .105 / max(.016, gap))), delta)
        self.target = max(0., min(value, self._view._limit))
        self._pull_target = value - self.target
        if self._pull_target * delta > 0:
            # Compress outward travel only; reversal stays direct.
            held = max(0., copysign(1., delta) * (base - self.target))
            self._pull_target = self._resist(self._pull_target, held)
        if direct:
            self._view._motion.stop()
            self._velocity = 0.
            self._move(self.target + self._pull_target)
        else:
            if not self._pull:
                # Accelerate the in-range part even if this notch will hit an
                # edge. A notch starting at the edge still stretches from rest.
                self._velocity = 1.8 * (self.target - current) * _SPRING_RATE
            self._animate()
        if self._pull_target and self._pull and not self.touching:
            self._view._release.start()
        else:
            self._view._release.stop()

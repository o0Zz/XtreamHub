import time


class Stopwatch:
    """Measures a duration and, optionally, the steps it is made of. Starts when it is created.

        watch = Stopwatch()
        loaded = self._reload()
        watch.lap("source")
        kept = [media for media in loaded if keep(media)]
        watch.lap("filters")
        _LOGGER.info(f"{len(kept)} media loaded in {watch}")
        # -> "... media loaded in 7.31 s (source: 7.02 s, filters: 0.05 s)"
    """

    def __init__(self, clock=time.monotonic):
        self.m_clock = clock
        self.m_start = clock()
        self.m_lap_start = self.m_start
        self.m_laps = {}

    def lap(self, name: str) -> float:
        """End a step: returns the seconds since the previous lap (or the start) and records them under `name`.
        A name used several times (a step inside a loop) sums up."""
        now = self.m_clock()
        seconds = now - self.m_lap_start
        self.m_lap_start = now
        self.m_laps[name] = self.m_laps.get(name, 0.0) + seconds
        return seconds

    def elapsed(self) -> float:
        """Seconds since the start."""
        return self.m_clock() - self.m_start

    def __str__(self) -> str:
        total = f"{self.elapsed():.2f} s"
        if not self.m_laps:
            return total
        return f"{total} ({', '.join(f'{name}: {seconds:.2f} s' for name, seconds in self.m_laps.items())})"

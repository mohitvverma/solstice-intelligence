class FaultInjector:
    def __init__(self, target: str | None = None, failures: int = 0):
        self._target = target
        self._remaining = failures

    def maybe_fail(self, target: str) -> None:
        if target != self._target or self._remaining <= 0:
            return
        self._remaining -= 1
        raise ConnectionError(
            f"Injected failure in '{target}'; {self._remaining} injected failure(s) remaining"
        )

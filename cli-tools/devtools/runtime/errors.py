from __future__ import annotations


class DevkitRuntimeError(Exception):
    """Base de los errores del runtime."""


class ValidationError(DevkitRuntimeError):
    def __init__(self, problems: list[str]) -> None:
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


class NotFound(DevkitRuntimeError):
    pass


class VersionConflict(DevkitRuntimeError):
    pass


class LockError(DevkitRuntimeError):
    pass


class TransitionError(DevkitRuntimeError):
    def __init__(self, problems: list[str]) -> None:
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


class PolicyViolation(DevkitRuntimeError):
    pass

"""Politique de verrouillage (pure, sans Django) : N échecs consécutifs → verrou temporaire."""


def is_locked(failures: int, max_failures: int) -> bool:
    return failures >= max_failures

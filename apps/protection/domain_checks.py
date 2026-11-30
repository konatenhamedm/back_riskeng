"""Résultat d'un relevé de protection : déduit quand exigé et mesuré sont chiffrés, sinon saisi (jamais « conforme » par défaut)."""
from decimal import Decimal


def evaluate(compare: str, required: Decimal | None, measured: Decimal | None, manual: str) -> str:
    if required is None or measured is None:
        return manual or 'NOT_ASSESSED'
    ok = {'GTE': measured >= required, 'LTE': measured <= required, 'EQ': measured == required}[compare]
    return 'CONFORM' if ok else 'NON_CONFORM'

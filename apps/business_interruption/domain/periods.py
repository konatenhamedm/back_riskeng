"""Cohérence des périodes d'indemnisation (pur, sans Django) : couverture de l'horizon de reprise, trous et chevauchements."""
from datetime import date, timedelta

DAYS_PER_MONTH = 30.4375


def days(start: date, end: date) -> int:
    return (end - start).days + 1


def months_covered(spans: list[tuple[date, date]]) -> int:
    """Durée cumulée arrondie au mois (une période du 1er janvier au 31 mars = 3 mois)."""
    return round(sum(days(s, e) for s, e in spans) / DAYS_PER_MONTH)


def gaps_and_overlaps(spans: list[tuple[date, date]]) -> tuple[list[tuple[date, date]], list[tuple[date, date]]]:
    """(trous, chevauchements) entre périodes triées : un trou est une période manquante, un chevauchement un double comptage."""
    ordered = sorted(spans)
    gaps, overlaps = [], []
    for (s1, e1), (s2, e2) in zip(ordered, ordered[1:]):
        nxt = e1 + timedelta(days=1)
        if s2 > nxt:
            gaps.append((nxt, s2 - timedelta(days=1)))
        elif s2 < nxt:
            overlaps.append((s2, min(e1, e2)))
    return gaps, overlaps

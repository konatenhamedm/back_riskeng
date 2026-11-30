"""Règles de complétude d'un contrôle (CdC §2) — pures, sans Django. Retournent la liste des éléments manquants."""
from dataclasses import dataclass

NOT_VERIFIED, SATISFACTORY, TO_IMPROVE, INSUFFICIENT, NOT_APPLICABLE = (
    'NOT_VERIFIED', 'SATISFACTORY', 'TO_IMPROVE', 'INSUFFICIENT', 'NOT_APPLICABLE')
RATINGS = (NOT_VERIFIED, SATISFACTORY, TO_IMPROVE, INSUFFICIENT, NOT_APPLICABLE)
DOCUMENTED_RATINGS = (SATISFACTORY, TO_IMPROVE, INSUFFICIENT)
ACTION_RATINGS = (TO_IMPROVE, INSUFFICIENT)

PENDING, NA_JUSTIFIED, NA_ANOMALY, DOCUMENTED, INCOMPLETE = 'PENDING', 'NA_JUSTIFIED', 'NA_ANOMALY', 'DOCUMENTED', 'INCOMPLETE'

LABELS = {
    'verification_mode': 'Mode de vérification', 'finding': 'Constat', 'evidence': 'Preuve référencée', 'assessed_on': 'Date',
    'engineer': 'Ingénieur', 'priority': 'Priorité', 'action': 'Action liée', 'na_reason': 'Motif de non-applicabilité',
    'measurement': 'Essai : valeur mesurée, unité et instrument',
}


@dataclass(frozen=True)
class Completeness:
    status: str
    missing: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {'status': self.status, 'missing': [{'code': c, 'label': LABELS[c]} for c in self.missing]}


def evaluate(*, rating, verification_mode, finding, evidence_count, assessed_on, has_engineer, na_reason, priority,
             action_count, test_measurement_ok) -> Completeness:
    if rating == NOT_VERIFIED:
        return Completeness(PENDING)
    if rating == NOT_APPLICABLE:
        return Completeness(NA_JUSTIFIED) if (na_reason or '').strip() else Completeness(NA_ANOMALY, ('na_reason',))
    missing = []
    if not verification_mode:
        missing.append('verification_mode')
    if not (finding or '').strip():
        missing.append('finding')
    if evidence_count < 1:
        missing.append('evidence')
    if not assessed_on:
        missing.append('assessed_on')
    if not has_engineer:
        missing.append('engineer')
    if verification_mode == 'DOCUMENTED_TEST' and not test_measurement_ok:
        missing.append('measurement')
    if rating in ACTION_RATINGS:
        if not priority:
            missing.append('priority')
        if action_count < 1:
            missing.append('action')
    return Completeness(INCOMPLETE if missing else DOCUMENTED, tuple(missing))


def summarize(statuses: list[str]) -> dict:
    """Numérateur / dénominateur : documentés sur applicables (hors non applicables justifiés)."""
    c = {s: statuses.count(s) for s in (PENDING, NA_JUSTIFIED, NA_ANOMALY, DOCUMENTED, INCOMPLETE)}
    total = len(statuses)
    applicable = total - c[NA_JUSTIFIED]
    return {'total': total, 'applicable': applicable, 'documented': c[DOCUMENTED], 'pending': c[PENDING], 'incomplete': c[INCOMPLETE],
            'na_justified': c[NA_JUSTIFIED], 'na_anomaly': c[NA_ANOMALY],
            'rate': round(c[DOCUMENTED] / applicable * 100, 2) if applicable else None}

"""Règles de gestion des actions (CdC §3) — pures, sans Django."""
from datetime import date, timedelta

OPEN, IN_PROGRESS, BLOCKED, CLOSED_VERIFIED, CANCELLED = 'OPEN', 'IN_PROGRESS', 'BLOCKED', 'CLOSED_VERIFIED', 'CANCELLED'
ACTIVE = (OPEN, IN_PROGRESS, BLOCKED)
TRACKING = {OPEN: (IN_PROGRESS, BLOCKED), IN_PROGRESS: (OPEN, BLOCKED), BLOCKED: (OPEN, IN_PROGRESS)}  # suivi courant ; clôture/annulation ont leurs propres règles
DEFAULT_TARGET_DAYS = {'P1': 0, 'P2': 30, 'P3': 90, 'P4': 180}


def urgency(priority: str) -> int:
    return int(priority[1:])


def most_urgent(priorities) -> str | None:
    """La plus urgente de plusieurs priorités (P1 > P2 > P3 > P4)."""
    ps = [p for p in priorities if p]
    return min(ps, key=urgency) if ps else None


def target_due(issued_on: date, target_days: int) -> date:
    """Échéance cible = date d'émission + délai du barème de la mission (P1 : jour même)."""
    return issued_on + timedelta(days=target_days)


def effective_due(agreed_due: date | None, target: date) -> tuple[date, str]:
    """Échéance retenue pour le retard : celle convenue ; à défaut la cible, et la base est signalée."""
    return (agreed_due, 'AGREED') if agreed_due else (target, 'TARGET')


def overdue(status: str, agreed_due: date | None, target: date, as_of: date) -> tuple[bool, int, str]:
    """(en retard ?, jours de retard, base). Seule une action active peut être en retard ; dépasser = strictement après."""
    due, basis = effective_due(agreed_due, target)
    if status not in ACTIVE or as_of <= due:
        return False, 0, basis
    return True, (as_of - due).days, basis


def p1_missing(priority: str, measure: str, recipient: str, notified_at) -> list[str]:
    """P1 : mesure conservatoire, destinataire et heure à consigner."""
    if priority != 'P1':
        return []
    out = []
    if not (measure or '').strip():
        out.append('p1_measure')
    if not (recipient or '').strip():
        out.append('p1_recipient')
    if not notified_at:
        out.append('p1_notified_at')
    return out


def closure_missing(evidence, closed_on, verifier) -> list[str]:
    """Clôture vérifiée : preuve, date et vérificateur."""
    return [k for k, v in (('evidence', evidence), ('closed_on', closed_on), ('verified_by', verifier)) if not v]


def tracking_allowed(current: str, target: str) -> bool:
    return target in TRACKING.get(current, ())


def budget_total(rows) -> int | float:
    """Budget d'une même intervention compté UNE fois, même si elle traite plusieurs constats : on somme par action, jamais par constat.
    rows = [(action_id, budget)] éventuellement répétés."""
    seen, total = set(), 0
    for aid, budget in rows:
        if aid not in seen and budget is not None:
            seen.add(aid)
            total += budget
    return total

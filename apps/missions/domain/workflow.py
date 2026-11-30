"""Circuit de validation d'un dossier de site (pur, sans Django).

préparation → visite en cours → soumis ⇄ à compléter → validé → publié
"""

PREPARATION, IN_PROGRESS, SUBMITTED, TO_COMPLETE, VALIDATED, PUBLISHED = (
    'PREPARATION', 'IN_PROGRESS', 'SUBMITTED', 'TO_COMPLETE', 'VALIDATED', 'PUBLISHED')

# (état courant, état cible) -> qui peut : 'engineer' (ingénieur affecté), 'reviewer' (responsable), 'signer' (responsable habilité)
TRANSITIONS: dict[tuple[str, str], str] = {
    (PREPARATION, IN_PROGRESS): 'engineer',
    (IN_PROGRESS, SUBMITTED): 'engineer',
    (TO_COMPLETE, SUBMITTED): 'engineer',
    (SUBMITTED, TO_COMPLETE): 'reviewer',
    (SUBMITTED, VALIDATED): 'reviewer',
    (VALIDATED, PUBLISHED): 'signer',
}


def required_actor(current: str, target: str) -> str | None:
    return TRANSITIONS.get((current, target))


def allowed_targets(current: str) -> list[str]:
    return [t for (c, t) in TRANSITIONS if c == current]


def can_transition(current: str, target: str, *, is_assigned_engineer: bool, is_reviewer: bool, can_sign: bool) -> bool:
    actor = required_actor(current, target)
    if actor is None:
        return False
    if actor == 'engineer':
        return is_assigned_engineer or is_reviewer
    if actor == 'reviewer':
        return is_reviewer
    return is_reviewer and can_sign  # publication : relecteur habilité à signer (le rôle admin seul ne suffit pas)

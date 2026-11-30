"""Mise en forme française des valeurs (pur) : l'arrondi se fait ICI, à l'affichage ; les données restent exactes."""
from decimal import ROUND_HALF_UP, Decimal


def fcfa(v, empty='À compléter') -> str:
    if v in (None, ''):
        return empty
    d = Decimal(str(v)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return f'{d:,}'.replace(',', ' ') + ' FCFA'


def number(v, places: int = 0, empty='—') -> str:
    if v in (None, ''):
        return empty
    d = Decimal(str(v)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    s = f'{d:,.{places}f}'.replace(',', ' ').replace('.', ',')
    return s


def pct(v, places: int = 2, empty='—') -> str:
    return empty if v in (None, '') else f'{number(v, places)} %'


def date(v, empty='—') -> str:
    if not v:
        return empty
    y, m, d = str(v)[:10].split('-')
    return f'{d}/{m}/{y}'


def calc(c: dict | None, unit='FCFA', places: int | None = None) -> str:
    """Résultat d'un calcul : valeur, « À compléter » (entrées manquantes) ou motif de blocage."""
    if not c:
        return '—'
    if c['status'] == 'OK':
        return fcfa(c['value']) if unit == 'FCFA' else (pct(c['value'], places if places is not None else 2) if unit == '%' else f"{number(c['value'], places or 1)} {unit}")
    if c['status'] == 'INCOMPLETE':
        return 'À compléter'
    return c.get('message') or 'Non calculable'

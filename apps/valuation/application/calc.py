"""Calculs de capitaux : chaque ligne est évaluée par une formule PARAMÉTRABLE (apps.formulas) ; ici on ne fait que fournir les entrées,
agréger les lignes incluses et rapprocher déclaré / évalué."""
from decimal import Decimal

from apps.formulas.application.service import Calc, Registry
from apps.valuation.infrastructure.models import Building, CapitalReconciliation, Category, Equipment, Ownership, StockBasis, StockItem

CATEGORY_LABEL = dict(Category.choices)


def building_calc(reg: Registry, b: Building) -> Calc:
    return reg.compute('BUILDING_VALUE', {'surface_retenue': b.retained_surface_m2, 'cout_unitaire': b.unit_rebuild_cost, 'couts_annexes': b.ancillary_costs})


def equipment_calc(reg: Registry, e: Equipment) -> Calc:
    fx = e.fx_rate if e.fx_rate is not None else (Decimal(1) if e.currency.upper() == 'XOF' else None)   # FCFA : change implicite = 1
    return reg.compute('EQUIPMENT_VALUE', {'quantite': e.quantity, 'prix_unitaire_devise': e.unit_price_fx, 'taux_change': fx, 'frais_annexes': e.ancillary_fcfa})


def stock_calcs(reg: Registry, s: StockItem) -> dict:
    """Deux bases calculées séparément (jour de visite et pointe) ; une seule est retenue pour le capital."""
    visit = reg.compute('STOCK_VALUE', {'quantite': s.quantity, 'cout_unitaire': s.unit_cost_visit})
    peak = reg.compute('STOCK_VALUE', {'quantite': s.quantity, 'cout_unitaire': s.unit_cost_peak})
    return {'visit_day': visit, 'peak': peak, 'retained': peak if s.retained_basis == StockBasis.PEAK else visit}


def category_of(obj) -> str:
    if isinstance(obj, Building):
        return Category.BUILDING
    if isinstance(obj, Equipment):
        return Category.EQUIPMENT
    return Category.STOCK_THIRD if obj.ownership == Ownership.THIRD_PARTY else Category.STOCK_OWN


def lines_by_category(reg: Registry, ms) -> dict[str, list[tuple[object, Calc]]]:
    out = {c: [] for c in Category.values}
    for b in Building.objects.filter(mission_site=ms):
        out[category_of(b)].append((b, building_calc(reg, b)))
    for e in Equipment.objects.filter(mission_site=ms):
        out[category_of(e)].append((e, equipment_calc(reg, e)))
    for s in StockItem.objects.filter(mission_site=ms):
        out[category_of(s)].append((s, stock_calcs(reg, s)['retained']))
    return out


def reconcile(reg: Registry, ms) -> dict:
    recs = {r.category: r for r in CapitalReconciliation.objects.filter(mission_site=ms)}
    grouped = lines_by_category(reg, ms)
    cats, subtotal_all, evaluated_all, declared_all, validated_all = [], Decimal(0), Decimal(0), Decimal(0), Decimal(0)
    incomplete, empty, declared_missing = [], [], 0
    for cat in Category.values:
        rec = recs.get(cat)
        lines = grouped[cat]
        included = [(o, c) for o, c in lines if o.included_in_capital]
        bad = [c for _, c in included if not c.ok]
        subtotal = sum((c.value for _, c in included if c.ok), Decimal(0))
        status = 'EMPTY' if not included else ('INCOMPLETE' if bad else 'COMPLETE')
        evaluated = subtotal if status == 'COMPLETE' else (Decimal(0) if status == 'EMPTY' else None)
        declared = rec.declared if rec else None
        gap = gap_pct = None
        if evaluated is not None and status == 'COMPLETE':
            gap, gap_pct = reg.compute('CAPITAL_GAP', {'declare': declared, 'evalue': evaluated}), reg.compute('CAPITAL_GAP_PCT', {'declare': declared, 'evalue': evaluated})
        blockers = []
        if status == 'EMPTY':
            blockers.append('Aucune ligne incluse dans cette catégorie.')
        if status == 'INCOMPLETE':
            blockers.append(f'Évaluation incomplète : {len(bad)} ligne(s) à compléter ou à corriger.')
        if not (rec and rec.is_reviewed):
            blockers.append('Inventaire non revu par le responsable.')
        if not (rec and rec.bases_comparable is True):
            blockers.append('Comparabilité des bases déclaré / évalué à confirmer.')
        stale = bool(rec and rec.validated_value is not None and evaluated is not None and rec.validated_value != evaluated)
        cats.append({
            'category': cat, 'label': CATEGORY_LABEL[cat], 'line_count': len(lines), 'included_count': len(included), 'incomplete_count': len(bad),
            'evaluation_status': status, 'subtotal_available': subtotal, 'evaluated': evaluated, 'declared': declared,
            'gap': gap.as_dict() if gap else None, 'gap_pct': gap_pct.as_dict() if gap_pct else None,
            'is_reviewed': bool(rec and rec.is_reviewed), 'bases_comparable': rec.bases_comparable if rec else None, 'comparability_note': rec.comparability_note if rec else '',
            'validated_value': rec.validated_value if rec else None, 'validated_at': rec.validated_at if rec else None, 'validated_formulas': rec.validated_formulas if rec else {},
            'stale': stale, 'can_validate': not blockers and status == 'COMPLETE', 'blockers': blockers,
        })
        subtotal_all += subtotal
        if status == 'INCOMPLETE':
            incomplete.append(cat)
        elif status == 'EMPTY':
            empty.append(cat)
        else:
            evaluated_all += evaluated
        if declared is not None:
            declared_all += declared
        elif status != 'EMPTY':
            declared_missing += 1
        if rec and rec.validated_value is not None:
            validated_all += rec.validated_value
    total_gap = total_gap_pct = None
    if not incomplete and declared_missing == 0 and len(empty) < len(Category.values):
        total_gap = reg.compute('CAPITAL_GAP', {'declare': declared_all, 'evalue': evaluated_all}).as_dict()
        total_gap_pct = reg.compute('CAPITAL_GAP_PCT', {'declare': declared_all, 'evalue': evaluated_all}).as_dict()
    return {'categories': cats, 'totals': {
        'subtotal_available': subtotal_all, 'evaluated': None if incomplete else evaluated_all, 'declared': declared_all if declared_missing == 0 else None,
        'validated': validated_all, 'incomplete_categories': incomplete, 'empty_categories': empty, 'gap': total_gap, 'gap_pct': total_gap_pct,
        'is_complete': not incomplete and len(empty) < len(Category.values)}}

"""Marge d'assurance, PE par période et totaux de scénario : calculés par les formules PARAMÉTRABLES (apps.formulas)."""
from decimal import Decimal

from apps.business_interruption.domain import periods as dp
from apps.business_interruption.infrastructure.models import InsuranceMargin, Scenario, ScenarioKind, ScenarioPeriod
from apps.formulas.application.service import Registry
from apps.missions.infrastructure.models import SiteDependency


def margin_report(reg: Registry, m: InsuranceMargin | None) -> dict:
    if m is None:
        return {'margin': None, 'rate': None}
    margin = reg.compute('INSURANCE_MARGIN', {'ca_reference': m.ca_reference, 'charges_deductibles': m.charges_deductibles, 'ajustements': m.adjustments})
    rate = reg.compute('MARGIN_RATE', {'marge': margin.value, 'ca_reference': m.ca_reference, 'base_validee': 1 if m.base_validated else 0}) if margin.ok \
        else reg.compute('MARGIN_RATE', {'marge': None, 'ca_reference': m.ca_reference, 'base_validee': 1 if m.base_validated else 0})
    return {'margin': margin.as_dict(), 'rate': rate.as_dict()}


def period_calc(reg: Registry, p: ScenarioPeriod):
    return reg.compute('PE_PERIOD', {'ca_attendu': p.expected_revenue, 'ca_residuel': p.residual_revenue, 'taux_marge': p.margin_rate,
                                     'economies_charges_fixes': p.fixed_charge_savings, 'frais_supplementaires': p.extra_costs})


def scenario_report(reg: Registry, sc: Scenario) -> dict:
    periods = list(sc.periods.all())
    spans = [(p.start_date, p.end_date) for p in periods if p.start_date and p.end_date and p.end_date >= p.start_date]
    gaps, overlaps = dp.gaps_and_overlaps(spans)
    rows, pe_total, complete = [], Decimal(0), 0
    for p in periods:
        c = period_calc(reg, p)
        issues = []
        if not (p.start_date and p.end_date):
            issues.append('Dates de début et de fin à renseigner.')
        elif p.end_date < p.start_date:
            issues.append('La fin précède le début.')
        elif any(p.start_date <= o_end and p.end_date >= o_start for o_start, o_end in overlaps):
            issues.append('Chevauchement avec une autre période (double comptage).')
        if not p.rate_validated:
            issues.append('Taux de marge non validé.')
        if not (p.source or '').strip():
            issues.append('Source non renseignée.')
        is_complete = c.ok and not issues
        if is_complete:
            pe_total += c.value
            complete += 1
        rows.append({'id': str(p.pk), 'calc': c.as_dict(), 'issues': issues, 'complete': is_complete,
                     'months': dp.months_covered([(p.start_date, p.end_date)]) if p.start_date and p.end_date and p.end_date >= p.start_date else None})
    dm = reg.compute('SCENARIO_NET_DAMAGE', {'dommages_batiments': sc.damage_buildings, 'dommages_materiels': sc.damage_equipment, 'dommages_stocks_propres': sc.damage_stock_own,
                                             'biens_de_tiers': sc.third_party_goods, 'frais': sc.extra_costs, 'sauvetage': sc.salvage})
    total = reg.compute('SCENARIO_TOTAL', {'dm_nets': dm.value, 'pe_total': pe_total}) if dm.ok else None
    covered = dp.months_covered(spans) if spans else 0
    horizon = sc.recovery_horizon_months
    blockers = []
    if not dm.ok:
        blockers.append(f'Dommages nets : {dm.message or "à compléter"}')
    if not periods:
        blockers.append('Aucune période de perte d’exploitation : le total ne peut pas être validé.')
    if len(rows) - complete:
        blockers.append(f'{len(rows) - complete} période(s) incomplète(s) : le total ne peut pas être validé.')
    if gaps:
        blockers.append('Période manquante entre ' + ' ; '.join(f'{a:%d/%m/%Y} et {b:%d/%m/%Y}' for a, b in gaps) + '.')
    if horizon is None:
        blockers.append('Horizon de reprise non renseigné.')
    elif periods and covered != horizon:
        blockers.append(f'Les périodes couvrent {covered} mois pour un horizon de reprise de {horizon} mois.')
    if sc.kind == ScenarioKind.COMMON:
        blockers += common_blockers(sc)
    if not sc.event.strip() and sc.kind != ScenarioKind.COMMON:
        pass
    return {'periods': rows, 'complete_periods': complete, 'total_periods': len(rows), 'pe_total': pe_total, 'dm_nets': dm.as_dict(),
            'total': total.as_dict() if total else None, 'partial': bool(blockers), 'months_covered': covered, 'gaps': [[str(a), str(b)] for a, b in gaps],
            'blockers': blockers, 'can_validate': not blockers}


def common_blockers(sc: Scenario) -> list[str]:
    """Scénario commun : événement, périmètre et hypothèses de dépendance documentés (CdC §4)."""
    out = []
    if not sc.event.strip():
        out.append('Événement commun à documenter.')
    site_ids = list(sc.sites.values_list('pk', flat=True))
    if len(site_ids) < 2:
        out.append('Périmètre : au moins deux sites.')
    if not sc.dependency_assumptions.strip():
        out.append('Hypothèses de dépendance à documenter.')
    elif len(site_ids) >= 2:
        real = sc.sites.values_list('site_id', flat=True)
        if not SiteDependency.objects.filter(mission=sc.mission, from_site_id__in=real, to_site_id__in=real).exists():
            out.append('Aucune dépendance déclarée entre les sites du périmètre (à déclarer dans la mission).')
    return out

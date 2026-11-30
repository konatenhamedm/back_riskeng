"""Synthèse multi-sites : construite à partir des rapports de site PUBLIÉS (version retenue), jamais des dossiers vivants."""
import datetime as dt
from decimal import Decimal

from apps.business_interruption.infrastructure.models import Scenario, ScenarioKind
from apps.formulas.application.service import Registry
from apps.missions.infrastructure.models import Mission, MissionSite, SiteStatus
from apps.reporting.application.snapshot import SITE_STATUS_LABEL, jsonable
from apps.reporting.infrastructure.models import Report, ReportKind, ReportStatus

CATEGORY_LABEL = {'BUILDING': 'Bâtiments', 'EQUIPMENT': 'Équipements', 'STOCK_OWN': 'Stocks propres', 'STOCK_THIRD': 'Biens de tiers (stocks)'}


def retained_report(ms: MissionSite) -> Report | None:
    """Dernière édition publiée du rapport de site : c'est elle que la synthèse retient."""
    return Report.objects.filter(mission_site=ms, kind=ReportKind.SITE, status=ReportStatus.PUBLISHED).order_by('-version_no').first()


def perimeter(mission: Mission) -> list[dict]:
    """Sites du périmètre approuvé : inclus (publiés, avec un rapport retenu) ou en attente."""
    out = []
    for ms in mission.mission_sites.filter(selected_in_scope=True).select_related('site', 'engineer'):
        rep = retained_report(ms) if ms.status == SiteStatus.PUBLISHED else None
        out.append({'mission_site': ms, 'report': rep, 'state': 'INCLUDED' if rep else 'PENDING'})
    return sorted(out, key=lambda x: x['mission_site'].site.name)


def _dec(x) -> Decimal | None:
    return None if x in (None, '') else Decimal(str(x))


def build_group_snapshot(mission: Mission, *, cutoff: dt.date, options: dict, editorial: dict | None = None, reg: Registry | None = None) -> dict:
    reg = reg or Registry.load()
    perim = perimeter(mission)
    included = [p for p in perim if p['state'] == 'INCLUDED']
    pending = [p for p in perim if p['state'] == 'PENDING']
    snaps = {str(p['mission_site'].pk): p['report'].snapshot for p in included}
    names = {str(p['mission_site'].pk): p['mission_site'].site.name for p in perim}

    sites = [{'code': p['mission_site'].site.permanent_code, 'name': p['mission_site'].site.name, 'status': p['mission_site'].status, 'status_label': SITE_STATUS_LABEL.get(p['mission_site'].status),
              'state': p['state'], 'engineer': p['mission_site'].engineer.full_name if p['mission_site'].engineer else '', 'retained_version': p['report'].version_no if p['report'] else None,
              'published_at': p['report'].published_at if p['report'] else None, 'activity': p['mission_site'].site.activity} for p in perim]

    exposures, doc_num, doc_den = [], 0, 0
    for sid, s in snaps.items():
        sm = s['summary']
        doc_num += sm['documented']
        doc_den += sm['applicable']
        exposures.append({'site': names[sid], 'ratings': s['ratings'], 'documented': sm['documented'], 'applicable': sm['applicable'], 'rate': sm['rate'],
                          'insufficient': s['ratings'].get('INSUFFICIENT', 0), 'to_improve': s['ratings'].get('TO_IMPROVE', 0),
                          'p1_open': sum(1 for a in s['actions'] if a['priority'] == 'P1' and a['status'] in ('OPEN', 'IN_PROGRESS', 'BLOCKED'))})
    group_rate = round(doc_num / doc_den * 100, 2) if doc_den else None     # taux groupe à partir des effectifs cumulés, pas d'une moyenne de taux

    conc, total_eval = [], Decimal(0)
    for sid, s in snaps.items():
        t = s['capitals']['totals']
        value = _dec(t['evaluated']) if t['evaluated'] is not None else _dec(t['subtotal_available'])
        conc.append({'site': names[sid], 'value': value, 'complete': t['evaluated'] is not None, 'validated': _dec(t['validated'])})
        total_eval += value or Decimal(0)
    for c in conc:
        c['share'] = round(float(c['value'] / total_eval * 100), 1) if total_eval and c['value'] is not None else None

    cats, incomplete_perimeters = [], []
    for key, label in CATEGORY_LABEL.items():
        declared, evaluated, by_site, complete = Decimal(0), Decimal(0), [], True
        for sid, s in snaps.items():
            c = next((x for x in s['capitals']['categories'] if x['category'] == key), None)
            if not c or c['evaluation_status'] == 'EMPTY':
                continue
            if c['evaluation_status'] == 'INCOMPLETE' or c['declared'] is None:
                complete = False
                incomplete_perimeters.append({'site': names[sid], 'category': label, 'reason': 'évaluation incomplète' if c['evaluation_status'] == 'INCOMPLETE' else 'valeur déclarée manquante'})
                by_site.append({'site': names[sid], 'declared': c['declared'], 'evaluated': c['evaluated'], 'gap': None, 'gap_pct': None})
                continue
            declared += _dec(c['declared'])
            evaluated += _dec(c['evaluated'])
            by_site.append({'site': names[sid], 'declared': c['declared'], 'evaluated': c['evaluated'], 'gap': c['gap'] and c['gap']['display'], 'gap_pct': c['gap_pct'] and c['gap_pct']['display']})
        gap = reg.compute('CAPITAL_GAP', {'declare': declared, 'evalue': evaluated}) if by_site else None
        gap_pct = reg.compute('CAPITAL_GAP_PCT', {'declare': declared, 'evalue': evaluated}) if by_site else None
        cats.append({'category': key, 'label': label, 'declared': declared, 'evaluated': evaluated, 'gap': gap and gap.as_dict(), 'gap_pct': gap_pct and gap_pct.as_dict(), 'complete': complete, 'sites': by_site})

    priority = []
    for sid, s in snaps.items():
        for a in s['actions']:
            if a['priority'] in ('P1', 'P2') and a['status'] in ('OPEN', 'IN_PROGRESS', 'BLOCKED'):
                priority.append({'site': names[sid], **{k: a[k] for k in ('code', 'priority', 'expected_result', 'responsible', 'target_due', 'agreed_due', 'overdue', 'days_late', 'status_label', 'budget')}})
    priority.sort(key=lambda a: (a['priority'], a['target_due'] or '', a['site']))

    scenarios = [{'site': names[sid], 'name': sc['name'], 'kind': sc['kind'], 'validated': sc['is_validated'], 'total': sc['total'], 'partial': sc['partial']} for sid, s in snaps.items() for sc in s['scenarios']]
    included_ms = {str(p['mission_site'].pk) for p in included}
    common = []
    for sc in Scenario.objects.filter(mission=mission, kind=ScenarioKind.COMMON).prefetch_related('sites'):
        perim_ids = {str(x.pk) for x in sc.sites.all()}
        common.append({'name': sc.name, 'event': sc.event, 'dependency_assumptions': sc.dependency_assumptions, 'validated': sc.is_validated, 'total': sc.validated_total,
                       'sites': [names.get(i, '—') for i in sorted(perim_ids)], 'perimeter_complete': perim_ids <= included_ms})

    inc_names, pend_names = [p['mission_site'].site.name for p in included], [p['mission_site'].site.name for p in pending]
    m = mission
    return jsonable({
        'meta': {'built_at': dt.datetime.now(dt.timezone.utc), 'cutoff_date': cutoff, 'language': 'fr'},
        'mission': {'reference': m.reference, 'object': m.object, 'mandant': m.mandant.name, 'insured': m.insured.name, 'start': m.start_date, 'end': m.end_date, 'manager': m.manager.full_name,
                    'organizations': [{'role': o.get_role_display(), 'name': o.organization.name} for o in m.organizations.select_related('organization')]},
        'perimeter': {'sites': sites, 'included': inc_names, 'pending': pend_names, 'total': len(perim), 'is_partial': bool(pend_names),
                      'note': (f"Les totaux couvrent {len(inc_names)} site(s) sur {len(perim)} : {', '.join(inc_names) or '—'}. En attente : {', '.join(pend_names)}." if pend_names
                               else f'Les totaux couvrent la totalité du périmètre approuvé ({len(perim)} site(s)).')},
        'group_rate': {'documented': doc_num, 'applicable': doc_den, 'rate': group_rate},
        'exposures': exposures, 'concentrations': conc, 'total_evaluated': total_eval, 'categories': cats, 'incomplete_perimeters': incomplete_perimeters,
        'priority_actions': priority, 'scenarios': scenarios, 'common_scenarios': common, 'editorial': editorial or {}, 'photos': [],
    })

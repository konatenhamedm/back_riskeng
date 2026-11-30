"""Instantané des données d'un rapport : tout ce que le document affiche, figé en JSON.

Un rapport publié ne relit JAMAIS le dossier vivant : la mise à jour ultérieure d'une action, d'un prix ou d'un scénario ne le modifie pas (CdC §5).
"""
import datetime as dt
from decimal import Decimal

from apps.actions.domain import rules as arules
from apps.actions.infrastructure.models import Action
from apps.business_interruption.application import calc as bcalc
from apps.business_interruption.infrastructure.models import InsuranceMargin, Scenario, ScenarioKind
from apps.evidence.infrastructure.models import Evidence
from apps.formulas.application.service import Registry
from apps.formulas.domain.engine import plain
from apps.inspections.application.use_cases import evaluate_control
from apps.inspections.domain import completeness as dom
from apps.inspections.infrastructure.models import AcceptedLimit, Control
from apps.missions.infrastructure.models import MissionSite, SiteDependency, SiteStatus
from apps.protection.infrastructure.models import ClaimHistory, Interview, ProtectionCheck, WaterAutonomyCheck
from apps.valuation.application import calc as vcalc
from apps.valuation.infrastructure.models import Building

RATING_LABEL = {'NOT_VERIFIED': 'Non vérifié', 'SATISFACTORY': 'Satisfaisant', 'TO_IMPROVE': 'À améliorer', 'INSUFFICIENT': 'Insuffisant', 'NOT_APPLICABLE': 'Non applicable'}
COMPLETENESS_LABEL = {'PENDING': 'En attente', 'NA_JUSTIFIED': 'N/A justifié', 'NA_ANOMALY': 'Anomalie : motif manquant', 'DOCUMENTED': 'Documenté', 'INCOMPLETE': 'Incomplet'}
ACTION_STATUS_LABEL = {'OPEN': 'Ouverte', 'IN_PROGRESS': 'En cours', 'BLOCKED': 'Bloquée', 'CLOSED_VERIFIED': 'Clôturée (vérifiée)', 'CANCELLED': 'Annulée'}
SITE_STATUS_LABEL = dict(MissionSite._meta.get_field('status').choices)
IMAGE_MIMES = ('image/jpeg', 'image/png', 'image/webp')


def jsonable(x):
    """Décimaux en chaînes exactes, dates en ISO : le résultat est directement stockable en JSON."""
    if isinstance(x, Decimal):
        return plain(x)
    if isinstance(x, (dt.date, dt.datetime)):
        return x.isoformat()
    if isinstance(x, dict):
        return {str(k): jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [jsonable(v) for v in x]
    return x


def _display(calc: dict | None):
    return None if not calc else {'status': calc['status'], 'value': calc['value'], 'display': calc.get('display'), 'message': calc.get('message', ''),
                                  'missing_labels': calc.get('missing_labels', []), 'version': calc.get('version'), 'formula': calc.get('formula')}


def effective_status(a: Action, cutoff: dt.date) -> str:
    """À la date d'arrêté : une clôture enregistrée après cette date ne compte pas (l'action était encore ouverte)."""
    if a.status == 'CLOSED_VERIFIED' and a.closed_on and a.closed_on > cutoff:
        return 'OPEN'
    return a.status


def build_site_snapshot(ms: MissionSite, *, cutoff: dt.date, options: dict, editorial: dict | None = None, reg: Registry | None = None) -> dict:
    reg = reg or Registry.load()
    m = ms.mission
    site = ms.site
    visits = list(ms.visits.prefetch_related('participants'))
    people, seen = [], set()
    for v in visits:
        for p in v.participants.all():
            key = (p.name, p.function)
            if key not in seen:
                seen.add(key)
                people.append({'name': p.name, 'function': p.function, 'organization': p.organization})
    restrictions = [{'date': v.visited_on, 'text': v.restrictions} for v in visits if v.restrictions.strip()]

    controls = list(Control.objects.filter(mission_site=ms).select_related('question__theme', 'question__module', 'zone', 'engineer').prefetch_related('measurements', 'evidences', 'actions'))
    rows, statuses, by_theme, ratings, incomplete_controls = [], [], {}, {k: 0 for k in RATING_LABEL}, []
    for c in controls:
        comp = evaluate_control(c)
        statuses.append(comp.status)
        ratings[c.rating] += 1
        th = by_theme.setdefault(c.question.theme.label, {'theme': c.question.theme.label, 'order': c.question.theme.order, 'statuses': [], 'ratings': {k: 0 for k in RATING_LABEL}})
        th['statuses'].append(comp.status)
        th['ratings'][c.rating] += 1
        rows.append({'code': c.question.code, 'theme': c.question.theme.label, 'question': c.question.label, 'rating': c.rating, 'rating_label': RATING_LABEL[c.rating],
                     'priority': c.priority, 'finding': c.finding, 'zone': c.zone.name if c.zone else '', 'status': comp.status, 'status_label': COMPLETENESS_LABEL[comp.status],
                     'missing': [dom.LABELS[x] for x in comp.missing], 'na_reason': c.na_reason})
        if comp.status in (dom.PENDING, dom.INCOMPLETE, dom.NA_ANOMALY):
            incomplete_controls.append({'code': c.question.code, 'question': c.question.label, 'status_label': COMPLETENESS_LABEL[comp.status], 'missing': [dom.LABELS[x] for x in comp.missing]})
    themes = [{'theme': t['theme'], **dom.summarize(t['statuses']), 'ratings': t['ratings']} for t in sorted(by_theme.values(), key=lambda t: (t['order'], t['theme']))]
    key_findings = [r for r in rows if r['rating'] in ('INSUFFICIENT', 'TO_IMPROVE')]
    key_findings.sort(key=lambda r: (0 if r['rating'] == 'INSUFFICIENT' else 1, r['priority'] or 'P9', r['code']))

    cap = vcalc.reconcile(reg, ms)
    capitals = {'categories': [{k: v for k, v in c.items() if k not in ('gap', 'gap_pct')} | {'gap': _display(c['gap']), 'gap_pct': _display(c['gap_pct'])} for c in cap['categories']],
                'totals': {**{k: v for k, v in cap['totals'].items() if k not in ('gap', 'gap_pct')}, 'gap': _display(cap['totals']['gap']), 'gap_pct': _display(cap['totals']['gap_pct'])}}
    buildings = [{'name': b.name, 'zone': b.zone.name if b.zone else '', 'surface': b.retained_surface_m2, 'unit_cost': b.unit_rebuild_cost, 'annexes': b.ancillary_costs, 'basis': b.basis,
                  'vat_included': b.vat_included, 'exclusions': b.exclusions, 'included': b.included_in_capital, 'third_party': b.ownership == 'THIRD_PARTY',
                  'calc': _display(vcalc.building_calc(reg, b).as_dict())} for b in Building.objects.filter(mission_site=ms).select_related('zone')]

    margin = InsuranceMargin.objects.filter(mission_site=ms).first()
    mrep = bcalc.margin_report(reg, margin) if margin else {'margin': None, 'rate': None}
    scenarios = []
    for sc in Scenario.objects.filter(mission_site=ms).prefetch_related('periods'):
        rep = bcalc.scenario_report(reg, sc)
        scenarios.append({'name': sc.name, 'kind': sc.kind, 'event': sc.event, 'hypotheses': sc.hypotheses, 'horizon': sc.recovery_horizon_months, 'is_validated': sc.is_validated,
                          'validated_total': sc.validated_total, 'dm_nets': _display(rep['dm_nets']), 'pe_total': rep['pe_total'], 'total': _display(rep['total']), 'partial': rep['partial'],
                          'blockers': rep['blockers'], 'months_covered': rep['months_covered'],
                          'periods': [{'label': p.label, 'start': p.start_date, 'end': p.end_date, 'rate': p.margin_rate, 'source': p.source, 'calc': _display(r['calc']), 'complete': r['complete'], 'issues': r['issues']}
                                      for p, r in zip(sc.periods.all(), rep['periods'])]})

    deps = [{'from': d.from_site.name, 'to': d.to_site.name, 'kind': d.kind, 'description': d.description, 'assumptions': d.assumptions, 'delay_days': d.delay_days, 'fallback': d.fallback_capacity}
            for d in SiteDependency.objects.filter(mission=m).filter(from_site=site).select_related('from_site', 'to_site')] \
        + [{'from': d.from_site.name, 'to': d.to_site.name, 'kind': d.kind, 'description': d.description, 'assumptions': d.assumptions, 'delay_days': d.delay_days, 'fallback': d.fallback_capacity}
           for d in SiteDependency.objects.filter(mission=m).filter(to_site=site).select_related('from_site', 'to_site')]
    water = [{'point': w.measure_point, 'volume': w.usable_volume_m3, 'flow': w.flow_m3h, 'limits': w.limits, 'instrument': w.instrument_ref, 'calc': _display(reg.compute('WATER_AUTONOMY', {'volume_utile': w.usable_volume_m3, 'debit': w.flow_m3h}).as_dict())}
             for w in WaterAutonomyCheck.objects.filter(mission_site=ms)]

    checks = [{'kind': c.get_kind_display(), 'criterion': c.criterion, 'required': c.required_value, 'measured': c.measured_value, 'unit': c.unit, 'compare': c.get_compare_display(),
               'result': c.result, 'result_label': c.get_result_display(), 'instrument': c.instrument_ref, 'date': c.measured_on, 'comment': c.comment} for c in ProtectionCheck.objects.filter(mission_site=ms)]
    claims = [{'date': c.occurred_on, 'cause': c.cause, 'amount': c.amount_fcfa, 'consequences': c.consequences, 'follow_up': c.follow_up, 'to_confirm': c.to_confirm, 'source': c.get_source_display()}
              for c in ClaimHistory.objects.filter(site=site)]
    interviews = [{'who': i.interviewee, 'function': i.function, 'date': i.held_on, 'statement': i.statement, 'corroboration': i.corroboration, 'corroboration_label': i.get_corroboration_display()}
                  for i in Interview.objects.filter(mission_site=ms)]

    last_visit = max((v.visited_on for v in visits), default=None)
    actions, a_status = [], {}
    for a in Action.objects.filter(mission_site=ms).exclude(status='CANCELLED').prefetch_related('controls__question').order_by('priority', 'target_due', 'code'):
        eff = effective_status(a, cutoff)
        late, days, basis = arules.overdue(eff, a.agreed_due, a.target_due, cutoff)
        a_status[eff] = a_status.get(eff, 0) + 1
        actions.append({'code': a.code, 'priority': a.priority, 'expected_result': a.expected_result, 'responsible': a.responsible, 'issued_on': a.issued_on, 'target_due': a.target_due,
                        'agreed_due': a.agreed_due, 'due_basis': basis, 'overdue': late, 'days_late': days, 'budget': a.budget_fcfa, 'obstacle': a.obstacle, 'status': eff,
                        'status_label': ACTION_STATUS_LABEL[eff], 'controls': [c.question.code for c in a.controls.all()], 'closed_on': a.closed_on if eff == 'CLOSED_VERIFIED' else None,
                        'closed_after_visit': bool(a.closed_on and last_visit and a.closed_on > last_visit and eff == 'CLOSED_VERIFIED'),
                        'p1_missing': arules.p1_missing(a.priority, a.p1_measure, a.p1_recipient, a.p1_notified_at) if eff in arules.ACTIVE else []})
    budget_total = arules.budget_total([(x['code'], Decimal(x['budget'])) for x in actions if x['budget'] is not None])

    all_ev = Evidence.objects.filter(mission_site=ms).select_related('zone', 'author').prefetch_related('controls__question')
    restricted_excluded = all_ev.filter(is_restricted=True).count()
    photos = []
    if options.get('photos', True):
        for e in all_ev.filter(is_restricted=False, mime__in=IMAGE_MIMES):       # une preuve à diffusion restreinte n'apparaît dans AUCUN export
            photos.append({'evidence_id': str(e.pk), 'caption': e.caption or e.original_name, 'zone': e.zone.name if e.zone else '', 'author': e.author.full_name if e.author else '',
                           'taken_at': e.taken_at or e.created_at, 'controls': sorted({c.question.code for c in e.controls.all()}), 'asset_path': None})

    accepted = [{'scope': l.get_scope_display(), 'reference': l.reference, 'description': l.description, 'reason': l.reason, 'by': l.accepted_by.full_name if l.accepted_by else '', 'at': l.created_at}
                for l in AcceptedLimit.objects.filter(mission_site=ms).select_related('accepted_by')]
    incomplete = []
    if incomplete_controls:
        incomplete.append({'kind': 'Contrôles', 'label': f'{len(incomplete_controls)} contrôle(s) non documenté(s)', 'items': incomplete_controls})
    for c in capitals['categories']:
        if c['evaluation_status'] == 'INCOMPLETE':
            incomplete.append({'kind': 'Capitaux', 'label': f"{c['label']} : évaluation incomplète ({c['incomplete_count']} ligne(s))", 'items': []})
        elif c['evaluation_status'] == 'COMPLETE' and c['validated_value'] is None:
            incomplete.append({'kind': 'Capitaux', 'label': f"{c['label']} : valeur non validée (estimation du cabinet)", 'items': []})
    for s in scenarios:
        if s['partial'] or not s['is_validated']:
            incomplete.append({'kind': 'Scénarios', 'label': f"« {s['name']} » : total non validé" + (f" — {s['blockers'][0]}" if s['blockers'] else ''), 'items': []})
    p1_open = [a for a in actions if a['p1_missing']]
    if p1_open:
        incomplete.append({'kind': 'Actions', 'label': f'{len(p1_open)} action(s) P1 sans mesure conservatoire consignée', 'items': []})

    return jsonable({
        'meta': {'built_at': dt.datetime.now(dt.timezone.utc), 'cutoff_date': cutoff, 'language': 'fr', 'last_visit': last_visit},
        'mission': {'reference': m.reference, 'object': m.object, 'mandant': m.mandant.name, 'insured': m.insured.name, 'start': m.start_date, 'end': m.end_date, 'manager': m.manager.full_name,
                    'organizations': [{'role': o.get_role_display(), 'name': o.organization.name} for o in m.organizations.select_related('organization')]},
        'site': {'code': site.permanent_code, 'name': site.name, 'address': site.address, 'city': site.city, 'country': site.country, 'activity': site.activity,
                 'operating_company': site.operating_company.name if site.operating_company else ''},
        'dossier': {'status': ms.status, 'status_label': SITE_STATUS_LABEL.get(ms.status, ms.status), 'engineer': ms.engineer.full_name if ms.engineer else '',
                    'validated_at': ms.validated_at, 'validated_by': ms.validated_by.full_name if ms.validated_by else '', 'questionnaire': str(ms.questionnaire_version) if ms.questionnaire_version else ''},
        'visit': {'dates': [v.visited_on for v in visits], 'participants': people, 'restrictions': restrictions},
        'limits': {'accepted': accepted, 'incomplete': incomplete, 'restricted_excluded': restricted_excluded},
        'ratings': ratings, 'summary': dom.summarize(statuses), 'themes': themes, 'controls': rows, 'key_findings': key_findings,
        'buildings': buildings, 'capitals': capitals, 'margin': {k: _display(v) for k, v in mrep.items()}, 'scenarios': scenarios, 'dependencies': deps, 'water': water, 'protection_checks': checks, 'claims': claims, 'interviews': interviews,
        'actions': actions, 'actions_by_status': a_status, 'budget_total': budget_total, 'photos': photos,
        'editorial': editorial or {},
    })

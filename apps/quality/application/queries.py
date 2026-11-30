"""Tableaux de bord et contrôle qualité : indicateurs calculés à la demande, jamais stockés, avec numérateur et dénominateur.

Périmètre (cabinet / mission / site) : toujours borné par les affectations de l'utilisateur ; les filtres s'y ajoutent.
"""
import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.utils import timezone

from apps.actions.domain import rules as arules
from apps.actions.infrastructure.models import Action
from apps.business_interruption.application import calc as bcalc
from apps.business_interruption.infrastructure.models import InsuranceMargin, Scenario, ScenarioKind
from apps.common.exceptions import DomainError
from apps.formulas.application.service import Registry
from apps.inspections.application.use_cases import evaluate_control
from apps.inspections.domain import completeness as dom
from apps.inspections.infrastructure.models import Control
from apps.missions.application import access
from apps.missions.infrastructure.models import Mission, MissionSite, SiteStatus
from apps.valuation.application import calc as vcalc

ACTIVE = arules.ACTIVE
RATING_LABEL = {'NOT_VERIFIED': 'Non vérifié', 'SATISFACTORY': 'Satisfaisant', 'TO_IMPROVE': 'À améliorer', 'INSUFFICIENT': 'Insuffisant', 'NOT_APPLICABLE': 'Non applicable'}
STATUS_LABEL = {'PENDING': 'Non vérifié', 'NA_JUSTIFIED': 'Non applicable justifié', 'NA_ANOMALY': 'N/A sans motif', 'DOCUMENTED': 'Documenté', 'INCOMPLETE': 'Incomplet'}
ACTION_LABEL = {'OPEN': 'Ouverte', 'IN_PROGRESS': 'En cours', 'BLOCKED': 'Bloquée', 'CLOSED_VERIFIED': 'Clôturée (vérifiée)', 'CANCELLED': 'Annulée'}


@dataclass
class Filters:
    scope: str = 'cabinet'
    mission: str | None = None
    mission_site: str | None = None
    engineer: int | None = None
    theme: str | None = None
    priority: str | None = None
    control_status: set[str] = field(default_factory=set)
    action_status: set[str] = field(default_factory=set)
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    as_of: dt.date = field(default_factory=timezone.localdate)

    @property
    def has_dates(self) -> bool:
        return bool(self.date_from or self.date_to)


def _date(v, name):
    if not v:
        return None
    try:
        return dt.date.fromisoformat(v)
    except ValueError:
        raise DomainError(f'{name} : date invalide (AAAA-MM-JJ).', 'invalid_date', status_code=400)


def parse_filters(p) -> Filters:
    f = Filters(scope=p.get('scope') or 'cabinet', mission=p.get('mission') or None, mission_site=p.get('mission_site') or None, theme=p.get('theme') or None,
                priority=p.get('priority') or None, date_from=_date(p.get('date_from'), 'date_from'), date_to=_date(p.get('date_to'), 'date_to'))
    if f.scope not in ('cabinet', 'mission', 'site'):
        raise DomainError('Périmètre inconnu (cabinet, mission ou site).', 'invalid_scope', status_code=400)
    if p.get('engineer'):
        try:
            f.engineer = int(p['engineer'])
        except ValueError:
            raise DomainError('Ingénieur invalide.', 'invalid_engineer', status_code=400)
    if f.priority and f.priority not in ('P1', 'P2', 'P3', 'P4'):
        raise DomainError('Priorité inconnue.', 'invalid_priority', status_code=400)
    f.control_status = {x.upper() for x in (p.get('control_status') or '').split(',') if x}
    f.action_status = {x.upper() for x in (p.get('action_status') or '').split(',') if x}
    if p.get('as_of'):
        f.as_of = _date(p['as_of'], 'as_of')
    return f


def sites_in_scope(user, f: Filters) -> list[MissionSite]:
    qs = access.visible_mission_sites(user)
    if f.scope == 'mission':
        if not f.mission:
            raise DomainError('Choisissez une mission.', 'mission_required', status_code=400)
        m = Mission.objects.filter(pk=f.mission).first()
        if m is None:
            raise DomainError('Mission introuvable.', 'not_found', status_code=404)
        if not access.can_view_mission(user, m):
            raise DomainError("Accès refusé : cette mission ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
        qs = qs.filter(mission=m)
    elif f.scope == 'site':
        if not f.mission_site:
            raise DomainError('Choisissez un dossier de site.', 'site_required', status_code=400)
        ms = MissionSite.objects.filter(pk=f.mission_site).first()
        if ms is None:
            raise DomainError('Dossier introuvable.', 'not_found', status_code=404)
        if not access.can_view_mission_site(user, ms):
            raise DomainError("Accès refusé : ce dossier ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
        qs = qs.filter(pk=ms.pk)
    if f.engineer:
        qs = qs.filter(engineer_id=f.engineer)
    return list(qs.select_related('site', 'mission', 'engineer').order_by('site__name', 'pk'))


# ───────────── contrôles ─────────────

def load_controls(sites, f: Filters, *, apply_filters=True) -> list[dict]:
    qs = (Control.objects.filter(mission_site__in=[s.pk for s in sites]).select_related('question__theme', 'zone')
          .prefetch_related('measurements', 'evidences', 'actions'))
    by_site = {s.pk: s for s in sites}
    rows = []
    for c in qs:
        comp = evaluate_control(c)
        ms = by_site[c.mission_site_id]
        rows.append({'id': str(c.pk), 'site_id': str(ms.pk), 'site': ms.site.name, 'mission': ms.mission.reference, 'engineer_id': ms.engineer_id, 'engineer': ms.engineer.full_name if ms.engineer else '—',
                     'code': c.question.code, 'question': c.question.label, 'theme_id': str(c.question.theme_id), 'theme': c.question.theme.label, 'theme_order': c.question.theme.order,
                     'rating': c.rating, 'rating_label': RATING_LABEL[c.rating], 'priority': c.priority, 'assessed_on': c.assessed_on, 'status': comp.status, 'status_label': STATUS_LABEL[comp.status],
                     'missing': [dom.LABELS[x] for x in comp.missing], 'finding': c.finding, 'has_action': any(a.status != 'CANCELLED' for a in c.actions.all()), 'dossier_status': ms.status})
    if not apply_filters:
        return rows
    if f.theme:
        rows = [r for r in rows if r['theme_id'] == f.theme]
    if f.priority:
        rows = [r for r in rows if r['priority'] == f.priority]
    if f.control_status:
        rows = [r for r in rows if r['status'] in f.control_status]
    if f.has_dates:   # un contrôle non encore apprécié n'a pas de date : il sort d'une vue « sur la période »
        rows = [r for r in rows if r['assessed_on'] and (not f.date_from or r['assessed_on'] >= f.date_from) and (not f.date_to or r['assessed_on'] <= f.date_to)]
    return rows


def summarize_controls(rows) -> dict:
    s = dom.summarize([r['status'] for r in rows])
    return {**s, 'numerator': s['documented'], 'denominator': s['applicable']}


# ───────────── actions ─────────────

def load_actions(sites, f: Filters, *, apply_filters=True) -> list[dict]:
    by_site = {s.pk: s for s in sites}
    last_visit = {s.pk: max((v.visited_on for v in s.visits.all()), default=None) for s in MissionSite.objects.filter(pk__in=by_site).prefetch_related('visits')}
    rows = []
    for a in Action.objects.filter(mission_site__in=list(by_site)).prefetch_related('controls__question'):
        ms = by_site[a.mission_site_id]
        late, days, basis = arules.overdue(a.status, a.agreed_due, a.target_due, f.as_of)
        lv = last_visit.get(a.mission_site_id)
        closed_after = bool(a.status == 'CLOSED_VERIFIED' and a.closed_on and lv and a.closed_on > lv)
        rows.append({'id': str(a.pk), 'site_id': str(ms.pk), 'site': ms.site.name, 'mission': ms.mission.reference, 'engineer_id': ms.engineer_id, 'engineer': ms.engineer.full_name if ms.engineer else '—',
                     'code': a.code, 'expected_result': a.expected_result, 'priority': a.priority, 'status': a.status, 'status_label': ACTION_LABEL[a.status], 'issued_on': a.issued_on,
                     'due': a.agreed_due or a.target_due, 'due_basis': basis, 'overdue': late, 'days_late': days, 'budget': a.budget_fcfa, 'closed_on': a.closed_on, 'closed_after_visit': closed_after,
                     'closed_at_visit': a.status == 'CLOSED_VERIFIED' and not closed_after, 'responsible': a.responsible, 'controls': [c.question.code for c in a.controls.all()],
                     'themes': sorted({c.question.theme_id.hex for c in a.controls.all()}), 'p1_missing': arules.p1_missing(a.priority, a.p1_measure, a.p1_recipient, a.p1_notified_at) if a.status in ACTIVE else []})
    if not apply_filters:
        return rows
    if f.priority:
        rows = [r for r in rows if r['priority'] == f.priority]
    if f.action_status:
        rows = [r for r in rows if r['status'] in f.action_status]
    if f.theme:
        rows = [r for r in rows if f.theme.replace('-', '') in r['themes']]
    if f.has_dates:
        rows = [r for r in rows if (not f.date_from or r['issued_on'] >= f.date_from) and (not f.date_to or r['issued_on'] <= f.date_to)]
    return rows


def summarize_actions(rows) -> dict:
    live = [r for r in rows if r['status'] != 'CANCELLED']
    active = [r for r in live if r['status'] in ACTIVE]
    by_status = defaultdict(int)
    for r in live:
        by_status[r['status']] += 1
    by_prio = defaultdict(int)
    for r in active:
        by_prio[r['priority']] += 1
    budget = arules.budget_total([(r['id'], Decimal(r['budget'])) for r in live if r['budget'] is not None])   # chaque action comptée une fois
    return {'total': len(live), 'active': len(active), 'by_status': dict(by_status), 'active_by_priority': dict(by_prio), 'overdue': sum(1 for r in active if r['overdue']),
            'overdue_on_target_basis': sum(1 for r in active if r['overdue'] and r['due_basis'] == 'TARGET'), 'p1_active': by_prio.get('P1', 0), 'budget': budget,
            'budget_missing': sum(1 for r in live if r['budget'] is None), 'closed_at_visit': sum(1 for r in live if r['closed_at_visit']), 'closed_after_visit': sum(1 for r in live if r['closed_after_visit'])}


# ───────────── capitaux et scénarios ─────────────

def aggregate_capitals(sites, reg: Registry) -> dict:
    cats = {}
    for ms in sites:
        rec = vcalc.reconcile(reg, ms)
        for c in rec['categories']:
            a = cats.setdefault(c['category'], {'category': c['category'], 'label': c['label'], 'declared': Decimal(0), 'evaluated': Decimal(0), 'subtotal': Decimal(0), 'sites_complete': 0, 'sites_incomplete': [], 'sites_total': 0, 'sites_missing_declared': 0})
            if c['evaluation_status'] == 'EMPTY':
                continue
            a['sites_total'] += 1
            a['subtotal'] += c['subtotal_available']
            if c['evaluation_status'] == 'INCOMPLETE':
                a['sites_incomplete'].append(ms.site.name)
                continue
            if c['declared'] is None:
                a['sites_missing_declared'] += 1
                a['sites_incomplete'].append(ms.site.name)
                continue
            a['declared'] += c['declared']
            a['evaluated'] += c['evaluated']
            a['sites_complete'] += 1
    out = []
    for key, a in cats.items():
        gap = reg.compute('CAPITAL_GAP', {'declare': a['declared'], 'evalue': a['evaluated']}) if a['sites_complete'] else None
        pct = reg.compute('CAPITAL_GAP_PCT', {'declare': a['declared'], 'evalue': a['evaluated']}) if a['sites_complete'] else None
        out.append({**a, 'gap': gap.as_dict() if gap else None, 'gap_pct': pct.as_dict() if pct else None, 'complete': not a['sites_incomplete']})
    return {'categories': out}


def scenario_rows(sites, reg: Registry) -> list[dict]:
    rows = []
    for sc in Scenario.objects.filter(mission_site__in=[s.pk for s in sites]).select_related('mission_site__site').prefetch_related('periods'):
        rep = bcalc.scenario_report(reg, sc)
        rows.append({'id': str(sc.pk), 'site_id': str(sc.mission_site_id), 'site': sc.mission_site.site.name, 'name': sc.name, 'kind': sc.kind, 'dm_nets': rep['dm_nets']['value'] if rep['dm_nets']['status'] == 'OK' else None,
                     'pe_total': rep['pe_total'], 'total': rep['total']['value'] if rep['total'] else None, 'validated': sc.is_validated, 'partial': rep['partial'], 'blockers': rep['blockers']})
    return rows


# ───────────── tableau de bord ─────────────

def dashboard(user, f: Filters) -> dict:
    sites = sites_in_scope(user, f)
    reg = Registry.load()
    controls = load_controls(sites, f)
    actions = load_actions(sites, f)
    cs = summarize_controls(controls)
    ratings = {k: 0 for k in RATING_LABEL}
    for r in controls:
        ratings[r['rating']] += 1
    by_theme = defaultdict(list)
    by_engineer = defaultdict(list)
    by_site = defaultdict(list)
    for r in controls:
        by_theme[(r['theme_order'], r['theme_id'], r['theme'])].append(r)
        by_engineer[(r['engineer_id'], r['engineer'])].append(r)
        by_site[r['site_id']].append(r)
    act_by_site = defaultdict(list)
    for a in actions:
        act_by_site[a['site_id']].append(a)
    cap = aggregate_capitals(sites, reg) if not f.has_dates else {'categories': []}
    return {
        'scope': {'scope': f.scope, 'sites': len(sites), 'as_of': f.as_of, 'filters': {'engineer': f.engineer, 'theme': f.theme, 'priority': f.priority, 'control_status': sorted(f.control_status),
                                                                                       'action_status': sorted(f.action_status), 'date_from': f.date_from, 'date_to': f.date_to}},
        'controls': {**cs, 'ratings': ratings, 'rating_labels': RATING_LABEL},
        'group_rate': {'numerator': cs['documented'], 'denominator': cs['applicable'], 'rate': cs['rate'], 'method': 'effectifs cumulés'},
        'by_theme': [{'theme_id': k[1], 'theme': k[2], **summarize_controls(v)} for k, v in sorted(by_theme.items(), key=lambda kv: (kv[0][0], kv[0][2]))],
        'by_engineer': [{'engineer_id': k[0], 'engineer': k[1], 'sites': len({r['site_id'] for r in v}), **summarize_controls(v)} for k, v in sorted(by_engineer.items(), key=lambda kv: kv[0][1])],
        'by_site': [{'site_id': str(s.pk), 'site': s.site.name, 'mission': s.mission.reference, 'status': s.status, 'status_label': s.get_status_display(), 'engineer': s.engineer.full_name if s.engineer else '—',
                     **summarize_controls(by_site.get(str(s.pk), [])), 'actions_active': summarize_actions(act_by_site.get(str(s.pk), []))['active']} for s in sites],
        'actions': summarize_actions(actions),
        'visit_vs_closure': {'findings_at_visit': sum(1 for r in controls if r['rating'] in ('INSUFFICIENT', 'TO_IMPROVE')), 'closures_at_visit': summarize_actions(actions)['closed_at_visit'],
                             'closures_after_visit': summarize_actions(actions)['closed_after_visit']},
        'capitals': cap, 'scenarios': scenario_rows(sites, reg),
    }


# ───────────── détail d'un indicateur (clic) ─────────────

def drill(user, f: Filters, indicator: str) -> dict:
    sites = sites_in_scope(user, f)
    kind, _, key = indicator.partition('.')
    if kind == 'controls':
        rows = load_controls(sites, f)
        label = 'Contrôles'
        if key == 'applicable':
            rows = [r for r in rows if r['status'] != 'NA_JUSTIFIED']
        elif key.startswith('rating:'):
            rows = [r for r in rows if r['rating'] == key.split(':', 1)[1]]
            label = f"Contrôles « {RATING_LABEL.get(key.split(':', 1)[1], key)} »"
        elif key.startswith('theme:'):
            rows = [r for r in rows if r['theme_id'] == key.split(':', 1)[1] and r['status'] != 'NA_JUSTIFIED']
        elif key in ('documented', 'pending', 'incomplete', 'na_justified', 'na_anomaly'):
            want = {'documented': 'DOCUMENTED', 'pending': 'PENDING', 'incomplete': 'INCOMPLETE', 'na_justified': 'NA_JUSTIFIED', 'na_anomaly': 'NA_ANOMALY'}[key]
            rows = [r for r in rows if r['status'] == want]
            label = f'Contrôles : {STATUS_LABEL[want].lower()}'
        elif key not in ('', 'all'):
            raise DomainError('Indicateur inconnu.', 'unknown_indicator', status_code=400)
        return {'kind': 'controls', 'label': label, 'count': len(rows), 'rows': rows}
    if kind == 'actions':
        rows = load_actions(sites, f)
        rows = [r for r in rows if r['status'] != 'CANCELLED']
        label = 'Actions'
        if key.startswith('status:'):
            rows = [r for r in rows if r['status'] == key.split(':', 1)[1]]
            label = f"Actions « {ACTION_LABEL.get(key.split(':', 1)[1])} »"
        elif key.startswith('priority:'):
            rows = [r for r in rows if r['priority'] == key.split(':', 1)[1] and r['status'] in ACTIVE]
            label = f"Actions actives {key.split(':', 1)[1]}"
        elif key == 'active':
            rows = [r for r in rows if r['status'] in ACTIVE]
        elif key == 'overdue':
            rows = [r for r in rows if r['overdue']]
            label = 'Actions en retard'
        elif key == 'closed_after_visit':
            rows = [r for r in rows if r['closed_after_visit']]
            label = 'Clôtures enregistrées après la visite'
        elif key == 'closed_at_visit':
            rows = [r for r in rows if r['closed_at_visit']]
            label = 'Clôtures à la visite'
        elif key not in ('', 'all'):
            raise DomainError('Indicateur inconnu.', 'unknown_indicator', status_code=400)
        return {'kind': 'actions', 'label': label, 'count': len(rows), 'rows': rows}
    if kind == 'capitals':
        reg = Registry.load()
        rows = []
        for ms in sites:
            for cat, lines in vcalc.lines_by_category(reg, ms).items():
                if key and cat != key:
                    continue
                for obj, c in lines:
                    rows.append({'site_id': str(ms.pk), 'site': ms.site.name, 'category': cat, 'name': obj.name, 'included': obj.included_in_capital, 'status': c.status, 'value': c.value,
                                 'message': c.message, 'id': str(obj.pk)})
        return {'kind': 'capitals', 'label': f"Lignes de capitaux{(' — ' + vcalc.CATEGORY_LABEL[key]) if key in vcalc.CATEGORY_LABEL else ''}", 'count': len(rows), 'rows': rows}
    if kind == 'scenarios':
        rows = scenario_rows(sites, Registry.load())
        return {'kind': 'scenarios', 'label': 'Scénarios', 'count': len(rows), 'rows': rows}
    raise DomainError('Indicateur inconnu.', 'unknown_indicator', status_code=400)


# ───────────── anomalies à lever (contrôle qualité) ─────────────

ANOMALY_TYPES = [
    ('NA_WITHOUT_REASON', 'Non applicable sans motif', 'high'), ('RATED_WITHOUT_ACTION', 'Constat « À améliorer » / « Insuffisant » sans action liée', 'high'),
    ('P1_NOT_CONSIGNED', 'Action P1 sans mesure conservatoire, destinataire ou heure', 'high'), ('OVERDUE_ACTION', 'Action en retard', 'high'),
    ('CAPITAL_INCOMPLETE', 'Évaluation de capitaux incomplète', 'high'), ('CAPITAL_NOT_VALIDATED', 'Capital non validé sur un dossier validé ou publié', 'high'),
    ('INCOMPLETE_CONTROL', 'Contrôle apprécié mais incomplet', 'medium'), ('NOT_VERIFIED_AT_SUBMISSION', 'Contrôle non vérifié sur un dossier soumis, validé ou publié', 'medium'),
    ('PRIORITY_UNDECIDED', 'Priorités divergentes non tranchées', 'medium'), ('SCENARIO_NOT_VALIDATED', 'Scénario : total partiel ou non validé', 'medium'),
    ('CAPITAL_DECLARED_MISSING', 'Valeur déclarée manquante', 'medium'), ('ACTION_WITHOUT_BUDGET', 'Action sans budget chiffré', 'low'), ('ACTION_WITHOUT_RESPONSIBLE', 'Action sans responsable', 'low'),
    ('MARGIN_BASE_NOT_VALIDATED', 'Marge d’assurance : base non validée', 'low'),
]


def anomalies(user, f: Filters) -> dict:
    sites = sites_in_scope(user, f)
    reg = Registry.load()
    out = defaultdict(list)

    def add(code, ms, ref, message, link, **extra):
        out[code].append({'site_id': str(ms.pk), 'site': ms.site.name, 'mission': ms.mission.reference, 'ref': ref, 'message': message, 'link': link, **extra})

    done = {SiteStatus.SUBMITTED, SiteStatus.VALIDATED, SiteStatus.PUBLISHED}
    by_site = {str(s.pk): s for s in sites}
    for r in load_controls(sites, f, apply_filters=False):
        ms = by_site[r['site_id']]
        link = {'type': 'control', 'id': r['id'], 'site_id': r['site_id']}
        if r['status'] == 'NA_ANOMALY':
            add('NA_WITHOUT_REASON', ms, r['code'], f"{r['question']}", link)
        if r['rating'] in ('INSUFFICIENT', 'TO_IMPROVE') and not r['has_action']:
            add('RATED_WITHOUT_ACTION', ms, r['code'], f"{r['rating_label']} — {r['question']}", link, priority=r['priority'])
        if r['status'] == 'INCOMPLETE' and [m for m in r['missing'] if m != 'Action liée']:
            add('INCOMPLETE_CONTROL', ms, r['code'], f"{r['question']} — manque : {', '.join(m for m in r['missing'] if m != 'Action liée')}", link)
        if r['status'] == 'PENDING' and ms.status in done:
            add('NOT_VERIFIED_AT_SUBMISSION', ms, r['code'], r['question'], link)
    for a in load_actions(sites, f, apply_filters=False):
        ms = by_site[a['site_id']]
        link = {'type': 'action', 'id': a['id'], 'site_id': a['site_id']}
        if a['status'] == 'CANCELLED':
            continue
        if a['p1_missing']:
            add('P1_NOT_CONSIGNED', ms, a['code'], a['expected_result'], link)
        if a['status'] in ACTIVE and a['overdue']:
            add('OVERDUE_ACTION', ms, a['code'], f"{a['expected_result']} — {a['days_late']} j de retard (base : {'échéance convenue' if a['due_basis'] == 'AGREED' else 'échéance cible'})", link)
        if a['status'] in ACTIVE and a['budget'] is None:
            add('ACTION_WITHOUT_BUDGET', ms, a['code'], a['expected_result'], link)
        if a['status'] in ACTIVE and not a['responsible'].strip():
            add('ACTION_WITHOUT_RESPONSIBLE', ms, a['code'], a['expected_result'], link)
    for ms in sites:
        link = {'type': 'calcs', 'id': str(ms.pk), 'site_id': str(ms.pk)}
        for c in vcalc.reconcile(reg, ms)['categories']:
            if c['evaluation_status'] == 'INCOMPLETE':
                add('CAPITAL_INCOMPLETE', ms, c['label'], f"{c['incomplete_count']} ligne(s) à compléter", link)
            elif c['evaluation_status'] == 'COMPLETE':
                if c['declared'] is None:
                    add('CAPITAL_DECLARED_MISSING', ms, c['label'], 'Valeur déclarée à renseigner pour calculer l’écart', link)
                if c['validated_value'] is None and ms.status in (SiteStatus.VALIDATED, SiteStatus.PUBLISHED):
                    add('CAPITAL_NOT_VALIDATED', ms, c['label'], 'Capital non validé alors que le dossier est validé : il sera présenté comme une estimation', link)
        margin = InsuranceMargin.objects.filter(mission_site=ms).first()
        scs = list(Scenario.objects.filter(mission_site=ms).prefetch_related('periods'))
        if margin and scs and not margin.base_validated:
            add('MARGIN_BASE_NOT_VALIDATED', ms, 'Marge', 'La base de calcul de la marge n’est pas validée', link)
        for sc in scs:
            rep = bcalc.scenario_report(reg, sc)
            if rep['partial'] or not sc.is_validated:
                add('SCENARIO_NOT_VALIDATED', ms, sc.name, (rep['blockers'][0] if rep['blockers'] else 'Total non validé'), link)
    for a in Action.objects.filter(mission_site__in=[s.pk for s in sites]).exclude(status__in=['CANCELLED']).prefetch_related('controls', 'decisions'):
        prios = {c.priority for c in a.controls.all() if c.priority} | {a.priority}
        if len(prios) > 1 and not a.decisions.exists() and a.status in ACTIVE:
            ms = by_site[str(a.mission_site_id)]
            add('PRIORITY_UNDECIDED', ms, a.code, f"Priorités en présence : {', '.join(sorted(prios))}", {'type': 'action', 'id': str(a.pk), 'site_id': str(ms.pk)})
    types = [{'code': c, 'label': l, 'severity': sev, 'count': len(out[c]), 'rows': out[c]} for c, l, sev in ANOMALY_TYPES]
    by_sev = {s: sum(t['count'] for t in types if t['severity'] == s) for s in ('high', 'medium', 'low')}
    return {'scope': {'scope': f.scope, 'sites': len(sites), 'as_of': f.as_of}, 'total': sum(t['count'] for t in types), 'by_severity': by_sev, 'types': types}

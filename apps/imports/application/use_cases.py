import hashlib
from dataclasses import dataclass, field

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from apps.accounts.application import audit
from apps.common.exceptions import DomainError
from apps.directory.application.use_cases import CreateSiteUseCase
from apps.directory.infrastructure.models import Organization, Site
from apps.imports.application.reader import read_sheet
from apps.imports.domain import spec as sp
from apps.imports.infrastructure.models import ImportJob, ImportRowError, JobKind, JobStatus, LegacyIdMap
from apps.questionnaires.infrastructure.models import ActivityModule, Question, QuestionnaireVersion, Theme, VersionStatus

CAT_FIELDS = ('theme_code', 'module_code', 'label', 'guidance', 'expected_checks', 'allowed_modes', 'is_required')


@dataclass
class Plan:
    sheet: str = ''
    records: list[dict] = field(default_factory=list)   # {'row','key','action','data'}
    errors: list[dict] = field(default_factory=list)    # {'level','row','field','message'}
    stats: dict = field(default_factory=dict)

    def err(self, row, fld, msg, level='error'):
        self.errors.append({'level': level, 'row': row, 'field': fld, 'message': msg})

    @property
    def blocking(self) -> int:
        return sum(1 for e in self.errors if e['level'] == 'error')


def _validate_common(parsed, spec, plan):
    """Champs obligatoires, doublons dans le fichier."""
    seen: dict[str, int] = {}
    valid = []
    for pr in parsed.rows:
        ok = True
        for req in spec.required:
            if not pr.values.get(req):
                plan.err(pr.row, req, f'Champ obligatoire « {req} » vide.')
                ok = False
        key = pr.values.get(spec.key_field) or ''
        if spec.kind == 'SITES' and not key:
            key = f"{sp.normalize(pr.values.get('name'))}|{sp.normalize(pr.values.get('city'))}"
        if key:
            if key in seen:
                plan.err(pr.row, spec.key_field, f'Doublon : « {key} » déjà présent ligne {seen[key]}.')
                ok = False
            else:
                seen[key] = pr.row
        if ok:
            valid.append((pr, key))
    return valid


def build_plan(job: ImportJob) -> Plan:
    spec = sp.SPECS[job.kind]
    parsed = read_sheet(job.file.path, spec)
    plan = Plan(sheet=parsed.sheet)
    for row, fld, msg in parsed.problems:
        plan.err(row, fld, msg)
    valid = _validate_common(parsed, spec, plan) if not parsed.problems else []
    existing = {m.legacy_key: m for m in LegacyIdMap.objects.filter(sheet=spec.sheet_name)}
    if job.kind == JobKind.CATALOGUE:
        _plan_catalogue(valid, existing, plan)
    else:
        _plan_sites(valid, existing, plan)
    c = {'create': 0, 'update': 0, 'unchanged': 0}
    for r in plan.records:
        c[r['action']] += 1
    plan.stats = {'sheet': parsed.sheet, 'rows_read': len(parsed.rows), 'blank_ignored': parsed.blank_ignored, 'to_create': c['create'],
                  'to_update': c['update'], 'unchanged': c['unchanged'], 'errors': plan.blocking, 'warnings': len(plan.errors) - plan.blocking}
    return plan


def _plan_catalogue(valid, existing, plan):
    version_map = LegacyIdMap.objects.filter(sheet='Checklist:version', legacy_key='main').first()
    version = QuestionnaireVersion.objects.filter(pk=version_map.object_id).first() if version_map else None
    cur = {q.code: q for q in version.questions.select_related('theme', 'module')} if version else {}
    for pr, key in valid:
        v = pr.values
        modes, unknown = sp.parse_modes(v.get('modes', ''))
        for u in unknown:
            plan.err(pr.row, 'modes', f"Mode de vérification non reconnu : « {u} » (ignoré).", 'warning')
        data = {'theme_label': v['theme'], 'theme_code': sp.slug_code(v['theme']),
                'module_label': '' if sp.is_common_module(v.get('module', '')) else v['module'],
                'module_code': '' if sp.is_common_module(v.get('module', '')) else sp.slug_code(v['module']),
                'label': v['label'], 'guidance': v.get('guidance', ''), 'expected_checks': v.get('expected_checks', ''),
                'allowed_modes': modes, 'is_required': sp.truthy(v.get('required', ''), True), 'order': pr.row}
        q = cur.get(key)
        if q is None:
            action = 'create'
        else:
            same = (q.theme.code == data['theme_code'] and (q.module.code if q.module else '') == data['module_code'] and q.label == data['label']
                    and q.guidance == data['guidance'] and q.expected_checks == data['expected_checks'] and list(q.allowed_modes) == modes
                    and q.is_required == data['is_required'])
            action = 'unchanged' if same else 'update'
        plan.records.append({'row': pr.row, 'key': key, 'action': action, 'data': data})


def _plan_sites(valid, existing, plan):
    for pr, key in valid:
        v = pr.values
        data = {'name': v['name'], 'address': v.get('address', ''), 'city': v.get('city', ''), 'activity': v.get('activity', ''), 'company': v.get('company', '')}
        m = existing.get(key)
        site = Site.objects.select_related('operating_company').filter(pk=m.object_id).first() if m else None
        if site is None:
            action = 'create'
        else:
            same = (site.name == data['name'] and site.address == data['address'] and site.city == data['city'] and site.activity == data['activity']
                    and (site.operating_company.name if site.operating_company else '') == data['company'])
            action = 'unchanged' if same else 'update'
        plan.records.append({'row': pr.row, 'key': key, 'action': action, 'data': data})


class PreviewImportUseCase:
    """Lit le fichier, valide et décrit ce qui serait fait — sans rien écrire dans les données métier."""

    @transaction.atomic
    def execute(self, *, upload, kind: str, actor=None) -> ImportJob:
        from django.conf import settings
        if kind not in sp.SPECS:
            raise DomainError('Type d\'import inconnu.', 'invalid_kind', status_code=400)
        if not upload.name.lower().endswith('.xlsx'):
            raise DomainError('Format attendu : classeur Excel .xlsx.', 'invalid_file_type', status_code=400)
        if upload.size > settings.UPLOAD_MAX_BYTES:
            raise DomainError('Fichier trop volumineux.', 'file_too_large', status_code=413)
        content = upload.read()
        job = ImportJob(kind=kind, filename=upload.name[:255], sha256=hashlib.sha256(content).hexdigest(), created_by=actor)
        job.file.save(f'{job.sha256[:16]}.xlsx', ContentFile(content), save=False)
        job.save()
        plan = build_plan(job)
        job.stats = plan.stats
        job.save(update_fields=['stats'])
        ImportRowError.objects.bulk_create([ImportRowError(job=job, sheet=plan.sheet, row=e['row'], field=e['field'], message=e['message'], level=e['level']) for e in plan.errors])
        return job


class ApplyImportUseCase:
    """Applique le plan. Bloqué s'il reste des erreurs, sauf `skip_errors` (applique uniquement les lignes valides)."""

    @transaction.atomic
    def execute(self, job: ImportJob, *, skip_errors=False, actor=None, request=None) -> ImportJob:
        if job.status == JobStatus.APPLIED:
            raise DomainError('Cet import a déjà été appliqué.', 'already_applied', status_code=409)
        plan = build_plan(job)
        if plan.blocking and not skip_errors:
            raise DomainError(f'{plan.blocking} erreur(s) à corriger avant l\'import.', 'import_has_errors', status_code=422)
        applier = _apply_catalogue if job.kind == JobKind.CATALOGUE else _apply_sites
        result = applier(plan)
        job.stats = {**plan.stats, **result}
        job.status = JobStatus.APPLIED
        job.applied_at = timezone.now()
        job.save(update_fields=['stats', 'status', 'applied_at', 'updated_at'])
        audit.record(audit.Action.VALUE_EDIT, actor=actor, request=request, obj=job, after={'import': job.kind, **job.stats})
        return job


def _remember(sheet, key, obj):
    LegacyIdMap.objects.update_or_create(sheet=sheet, legacy_key=key, defaults={'object_type': obj.__class__.__name__, 'object_id': obj.pk})


def _apply_catalogue(plan: Plan) -> dict:
    todo = [r for r in plan.records if r['action'] != 'unchanged']
    vm = LegacyIdMap.objects.filter(sheet='Checklist:version', legacy_key='main').first()
    version = QuestionnaireVersion.objects.filter(pk=vm.object_id).first() if vm else None
    if todo and version is not None and version.status != VersionStatus.DRAFT:
        raise DomainError("La version issue de l'import est publiée : créez un nouveau brouillon (copie) avant de relancer.", 'version_locked', status_code=409)
    if todo and version is None:
        n = (QuestionnaireVersion.objects.order_by('-version_no').values_list('version_no', flat=True).first() or 0) + 1
        version = QuestionnaireVersion.objects.create(name='Catalogue importé du classeur', version_no=n, notes='Import Excel (feuille Checklist)')
        _remember('Checklist:version', 'main', version)
    created = updated = 0
    for r in todo:
        d = r['data']
        theme, _ = Theme.objects.get_or_create(code=d['theme_code'], defaults={'label': d['theme_label'], 'order': Theme.objects.count() + 1})
        module = ActivityModule.objects.get_or_create(code=d['module_code'], defaults={'label': d['module_label']})[0] if d['module_code'] else None
        fields = dict(theme=theme, module=module, label=d['label'], guidance=d['guidance'], expected_checks=d['expected_checks'],
                      allowed_modes=d['allowed_modes'], is_required=d['is_required'], order=d['order'])
        q = Question.objects.filter(version=version, code=r['key']).first()
        if q is None:
            q = Question.objects.create(version=version, code=r['key'], **fields)
            created += 1
        else:
            for k, v in fields.items():
                setattr(q, k, v)
            q.save()
            updated += 1
        _remember('Checklist', r['key'], q)
    return {'created': created, 'updated': updated, 'version_id': str(version.pk) if version else None}


def _apply_sites(plan: Plan) -> dict:
    created = updated = 0
    for r in plan.records:
        if r['action'] == 'unchanged':
            continue
        d = r['data']
        company = Organization.objects.get_or_create(name=d['company'])[0] if d['company'] else None
        fields = dict(name=d['name'], address=d['address'], city=d['city'], activity=d['activity'], operating_company=company)
        m = LegacyIdMap.objects.filter(sheet='Sites', legacy_key=r['key']).first()
        site = Site.objects.filter(pk=m.object_id).first() if m else None
        if site is None:
            site = CreateSiteUseCase().execute(**fields)
            created += 1
        else:
            for k, v in fields.items():
                setattr(site, k, v)
            site.save()
            updated += 1
        _remember('Sites', r['key'], site)
    return {'created': created, 'updated': updated}

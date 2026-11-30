import datetime as dt
import hashlib
import io
import zipfile

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from PIL import Image as PILImage, ImageOps

from apps.accounts.application import audit
from apps.common.exceptions import DomainError
from apps.common.roles import Role
from apps.evidence.infrastructure.models import Evidence
from apps.formulas.application.service import Registry
from apps.imports.infrastructure.models import private_storage
from apps.missions.application import access
from apps.missions.application.use_cases import TransitionSiteUseCase
from apps.missions.infrastructure.models import Mission, MissionSite, SiteStatus
from apps.reporting.application.group_doc import build_group_document
from apps.reporting.application.group_snapshot import build_group_snapshot, perimeter, retained_report
from apps.reporting.application.site_doc import build_site_document
from apps.reporting.application.snapshot import build_site_snapshot
from apps.reporting.infrastructure.docx_renderer import render_docx
from apps.reporting.infrastructure.models import (ALL_SECTIONS, DEFAULT_FOOTER, Report, ReportFile, ReportKind, ReportSite, ReportStatus, ReportTemplate, Stamp)
from apps.reporting.infrastructure.pdf_renderer import render_pdf

DEFAULT_OPTIONS = {'photos': True, 'controls': True, 'charts': True}
ENGINEER_FIELDS = {'summary', 'activity', 'exposures', 'claims', 'fallback_solutions', 'engineer_opinion'}
MANAGER_FIELDS = ENGINEER_FIELDS | {'reviewer_opinion', 'conclusion'}
MAX_DOCX = 25 * 1024 * 1024


# ───────────── modèles ─────────────

def default_template(kind: str) -> ReportTemplate:
    t = ReportTemplate.objects.filter(kind=kind, is_active=True, is_default=True).first() or ReportTemplate.objects.filter(kind=kind, is_active=True).first()
    if t:
        return t
    return ReportTemplate.objects.create(kind=kind, name='Modèle standard RISE’ING', footer_text=DEFAULT_FOOTER, sections=list(ALL_SECTIONS), is_default=True)


def template_dict(t: ReportTemplate | None, kind: str) -> dict:
    t = t or default_template(kind)
    path = t.base_docx.path if t.base_docx and t.base_docx.name else None
    return {'cover_title': t.cover_title, 'footer_text': t.footer_text, 'sections': t.sections or list(ALL_SECTIONS), 'base_docx_path': path}


# ───────────── droits ─────────────

def can_draft(user, report_or_ms, kind=None) -> bool:
    if kind == ReportKind.GROUP:
        return user.role == Role.REVIEWER and report_or_ms.manager_id == user.id
    ms: MissionSite = report_or_ms
    return access.is_site_manager(user, ms) or (ms.engineer_id == user.id and ms.status != SiteStatus.PREPARATION)


def assert_manager_of(user, mission: Mission):
    if not (user.role == Role.REVIEWER and mission.manager_id == user.id):
        raise DomainError('Réservé au responsable de la mission.', 'forbidden', status_code=403)


def can_view(user, r: Report) -> bool:
    if r.kind == ReportKind.GROUP:
        return user.role == Role.ADMIN or (user.role == Role.REVIEWER and r.mission.manager_id == user.id)
    return access.can_view_mission_site(user, r.mission_site)


# ───────────── photos ─────────────

def _resize(data: bytes) -> bytes:
    img = ImageOps.exif_transpose(PILImage.open(io.BytesIO(data)))
    img.thumbnail((1400, 1400))
    out = io.BytesIO()
    img.convert('RGB').save(out, 'JPEG', quality=80, optimize=True)
    return out.getvalue()


def load_photo(p: dict) -> bytes | None:
    try:
        if p.get('asset_path'):
            with private_storage().open(p['asset_path'], 'rb') as fh:
                return fh.read()
        ev = Evidence.objects.get(pk=p['evidence_id'])
        if ev.is_restricted:                      # garde-fou : jamais d'image restreinte dans un export
            return None
        with ev.file.open('rb') as fh:
            return _resize(fh.read())
    except Exception:
        return None


# ───────────── construction ─────────────

def build_snapshot(report: Report, reg: Registry | None = None) -> dict:
    reg = reg or Registry.load()
    opts = {**DEFAULT_OPTIONS, **(report.options or {})}
    if report.kind == ReportKind.SITE:
        return build_site_snapshot(report.mission_site, cutoff=report.cutoff_date, options=opts, editorial=report.editorial, reg=reg)
    return build_group_snapshot(report.mission, cutoff=report.cutoff_date, options=opts, editorial=report.editorial, reg=reg)


def _sync_report_sites(report: Report):
    if report.kind != ReportKind.GROUP:
        report.report_sites.all().delete()
        if report.mission_site_id:
            ReportSite.objects.create(report=report, mission_site=report.mission_site, state=ReportSite.State.INCLUDED)
        return
    report.report_sites.all().delete()
    for p in perimeter(report.mission):
        ReportSite.objects.create(report=report, mission_site=p['mission_site'], state=p['state'], retained_report=p['report'], retained_version=p['report'].version_no if p['report'] else None)


def _read(stamp: Stamp) -> bytes:
    with stamp.image.open('rb') as fh:
        return fh.read()


def _stamps_for(actor) -> list[tuple[str, bytes]]:
    """Cachet du cabinet ; cachet nominatif seulement si son titulaire publie et a le droit de signer (CdC §5)."""
    out = []
    firm = Stamp.objects.filter(kind=Stamp.Kind.FIRM, is_active=True).first()
    if firm:
        out.append((firm.label, _read(firm)))
    if actor.can_sign_technical_opinion:
        mine = Stamp.objects.filter(kind=Stamp.Kind.PERSONAL, user=actor, is_active=True).first()
        if mine:
            out.append((mine.label, _read(mine)))
    return out


def build_document(report: Report, *, stamps=None):
    t = template_dict(report.template, report.kind)
    opts = {**DEFAULT_OPTIONS, **(report.options or {})}
    ctx = {'version': report.version_no, 'status': report.status, 'validator': report.validator.full_name if report.validator else '', 'author': report.author.full_name if report.author else '',
           'published_at': report.published_at, 'stamps': stamps or [], 'base_docx_path': t['base_docx_path']}
    if report.kind == ReportKind.SITE:
        return build_site_document(report.snapshot, template=t, options=opts, ctx=ctx, photo_loader=load_photo)
    return build_group_document(report.snapshot, template=t, options=opts, ctx=ctx)


def render(report: Report, fmt: str, *, stamps=None) -> bytes:
    doc = build_document(report, stamps=stamps)
    return render_docx(doc) if fmt == 'DOCX' else render_pdf(doc)


# ───────────── cas d'usage ─────────────

class CreateReportUseCase:
    @transaction.atomic
    def execute(self, *, actor, kind: str, mission: Mission | None = None, mission_site: MissionSite | None = None, template=None, cutoff_date=None, options=None, title='', request=None) -> Report:
        if kind == ReportKind.SITE:
            if mission_site is None:
                raise DomainError('Choisissez un dossier de site.', 'site_required', status_code=400)
            if not can_draft(actor, mission_site):
                raise DomainError("Seul l'ingénieur affecté ou le responsable de la mission peut produire ce rapport.", 'forbidden', status_code=403)
            if mission_site.status == SiteStatus.PREPARATION:
                raise DomainError("La visite n'a pas démarré : il n'y a rien à rapporter.", 'visit_not_started')
            mission = mission_site.mission
        else:
            if mission is None:
                raise DomainError('Choisissez une mission.', 'mission_required', status_code=400)
            if not can_draft(actor, mission, ReportKind.GROUP):
                raise DomainError('Réservé au responsable de la mission.', 'forbidden', status_code=403)
        if template is not None and template.kind != kind:
            raise DomainError('Ce modèle ne correspond pas au type de rapport.', 'template_kind', status_code=400)
        r = Report(kind=kind, mission=mission, mission_site=mission_site if kind == ReportKind.SITE else None, template=template or default_template(kind), cutoff_date=cutoff_date or timezone.localdate(),
                   options={**DEFAULT_OPTIONS, **(options or {})}, title=title, author=actor)
        r.snapshot = build_snapshot(r)
        r.is_partial = bool(r.snapshot.get('perimeter', {}).get('is_partial')) if kind == ReportKind.GROUP else False
        r.save()
        _sync_report_sites(r)
        return r


class RefreshReportUseCase:
    """Relit le dossier (brouillon seulement) : un rapport publié ne se rafraîchit jamais."""

    @transaction.atomic
    def execute(self, report: Report, *, actor) -> Report:
        if report.status != ReportStatus.DRAFT:
            raise DomainError('Un rapport publié est figé : créez une nouvelle édition.', 'report_published', status_code=409)
        _assert_can_edit(actor, report)
        report.snapshot = build_snapshot(report)
        report.is_partial = bool(report.snapshot.get('perimeter', {}).get('is_partial')) if report.kind == ReportKind.GROUP else False
        report.save(update_fields=['snapshot', 'is_partial', 'updated_at'])
        _sync_report_sites(report)
        return report


def _assert_can_edit(actor, report: Report):
    ok = can_draft(actor, report.mission, ReportKind.GROUP) if report.kind == ReportKind.GROUP else can_draft(actor, report.mission_site)
    if not ok:
        raise DomainError("Vous ne pouvez pas modifier ce rapport.", 'forbidden', status_code=403)


class UpdateReportUseCase:
    @transaction.atomic
    def execute(self, report: Report, *, actor, editorial=None, title=None, cutoff_date=None, options=None, template=None) -> Report:
        if report.status != ReportStatus.DRAFT:
            raise DomainError('Un rapport publié est figé : créez une nouvelle édition.', 'report_published', status_code=409)
        _assert_can_edit(actor, report)
        manager = access.is_site_manager(actor, report.mission_site) if report.kind == ReportKind.SITE else True
        allowed = MANAGER_FIELDS if manager else ENGINEER_FIELDS
        if editorial is not None:
            bad = set(editorial) - MANAGER_FIELDS
            if bad:
                raise DomainError(f"Champ(s) inconnu(s) : {', '.join(sorted(bad))}.", 'unknown_field', status_code=400)
            forbidden = set(editorial) - allowed
            if forbidden:
                raise DomainError(f"Réservé au relecteur : {', '.join(sorted(forbidden))}.", 'manager_only_field', status_code=403)
            report.editorial = {**report.editorial, **editorial}
        if title is not None:
            report.title = title
        if template is not None:
            if template.kind != report.kind:
                raise DomainError('Ce modèle ne correspond pas au type de rapport.', 'template_kind', status_code=400)
            report.template = template
        rebuild = False
        if cutoff_date is not None and cutoff_date != report.cutoff_date:
            report.cutoff_date, rebuild = cutoff_date, True
        if options is not None and {**DEFAULT_OPTIONS, **options} != report.options:
            report.options, rebuild = {**DEFAULT_OPTIONS, **options}, True
        if rebuild:
            report.snapshot = build_snapshot(report)
        else:
            report.snapshot = {**report.snapshot, 'editorial': report.editorial}
        report.save()
        return report


def _copy_photos(report: Report):
    """Copie les photos retenues dans le stockage du rapport : le rapport publié ne dépend plus des pièces du dossier."""
    storage = private_storage()
    for p in report.snapshot.get('photos', []):
        data = load_photo(p)
        if data:
            p['asset_path'] = storage.save(f'reports/{report.pk}/photos/{p["evidence_id"]}.jpg', ContentFile(data))


class PublishReportUseCase:
    @transaction.atomic
    def execute(self, report: Report, *, actor, request=None) -> Report:
        if report.status != ReportStatus.DRAFT:
            raise DomainError('Ce rapport est déjà publié.', 'already_published', status_code=409)
        if report.kind == ReportKind.SITE:
            ms = report.mission_site
            if not access.is_site_manager(actor, ms):
                raise DomainError('Réservé au responsable de la mission.', 'forbidden', status_code=403)
            if ms.status not in (SiteStatus.VALIDATED, SiteStatus.PUBLISHED):
                raise DomainError('Le dossier doit être validé par le relecteur avant la publication du rapport.', 'site_not_validated', status_code=422)
        else:
            assert_manager_of(actor, report.mission)
            if not any(p['state'] == 'INCLUDED' for p in perimeter(report.mission)):
                raise DomainError("Aucun site publié : publiez d'abord au moins un rapport de site.", 'no_published_site', status_code=422)
        if not actor.can_sign_technical_opinion:
            raise DomainError("Vous n'avez pas l'habilitation de signature d'avis technique.", 'forbidden', status_code=403)
        reg = Registry.load()
        report.snapshot = build_snapshot(report, reg)                       # état du dossier au moment de la publication
        scope = Report.objects.filter(mission=report.mission, kind=report.kind, mission_site=report.mission_site).exclude(version_no__isnull=True)
        report.version_no = (scope.aggregate(m=Max('version_no'))['m'] or 0) + 1
        report.validator, report.published_at = actor, timezone.now()
        report.is_partial = bool(report.snapshot.get('perimeter', {}).get('is_partial')) if report.kind == ReportKind.GROUP else False
        if report.kind == ReportKind.SITE:
            _copy_photos(report)
        report.status = ReportStatus.PUBLISHED
        stamps = _stamps_for(actor)
        for fmt in ('DOCX', 'PDF'):
            data = render(report, fmt, stamps=stamps)
            rf = ReportFile(report=report, format=fmt, sha256=hashlib.sha256(data).hexdigest(), size=len(data), author=actor)
            rf.file.save(f"{report.mission.reference}-{(report.mission_site.site.permanent_code if report.mission_site else 'GROUPE')}-ed{report.version_no}.{fmt.lower()}", ContentFile(data), save=False)
            rf.save()
        report.save()
        scope.filter(status=ReportStatus.PUBLISHED).exclude(pk=report.pk).update(status=ReportStatus.SUPERSEDED)
        _sync_report_sites(report)
        if report.kind == ReportKind.SITE:
            ms = report.mission_site
            if ms.status == SiteStatus.VALIDATED:
                TransitionSiteUseCase().execute(ms, target=SiteStatus.PUBLISHED, actor=actor, request=request, via_report=True)
            MissionSite.objects.filter(pk=ms.pk).update(retained_report_version=report.version_no)
        audit.record(audit.Action.PUBLISH, actor=actor, request=request, obj=report, after={'kind': report.kind, 'edition': report.version_no, 'partial': report.is_partial,
                                                                                         'files': {f.format: f.sha256 for f in report.files.all()}})
        return report


class DepositReturnedDocxUseCase:
    """Un Word modifié à la main après export n'est tracé que si le cabinet dépose le fichier remis."""

    @transaction.atomic
    def execute(self, report: Report, *, actor, upload, note='', request=None) -> ReportFile:
        if report.status == ReportStatus.DRAFT:
            raise DomainError("Publiez d'abord le rapport : seule une édition publiée peut recevoir un Word modifié.", 'report_not_published', status_code=409)
        if report.kind == ReportKind.SITE:
            if not access.is_site_manager(actor, report.mission_site):
                raise DomainError('Réservé au responsable de la mission.', 'forbidden', status_code=403)
        else:
            assert_manager_of(actor, report.mission)
        if upload.size > MAX_DOCX:
            raise DomainError('Fichier trop volumineux.', 'file_too_large', status_code=413)
        data = upload.read()
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                ok = 'word/document.xml' in z.namelist()
        except zipfile.BadZipFile:
            ok = False
        if not ok or not upload.name.lower().endswith('.docx'):
            raise DomainError('Un document Word (.docx) valide est attendu.', 'invalid_docx', status_code=400)
        rf = ReportFile(report=report, format=ReportFile.Format.DOCX_RETURNED, sha256=hashlib.sha256(data).hexdigest(), size=len(data), author=actor, note=note)
        rf.file.save(f'{report.pk}-modifie-{rf.sha256[:8]}.docx', ContentFile(data), save=False)
        rf.save()
        audit.record(audit.Action.VALUE_EDIT, actor=actor, request=request, obj=report, after={'returned_docx': rf.sha256, 'edition': report.version_no})
        return rf

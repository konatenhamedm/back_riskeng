"""Portail client externe : création, ouverture et téléchargement d'un partage. Aucune donnée n'est exposée sans jeton + code."""
import hashlib
import io
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.mail import send_mail
from django.utils import timezone

from apps.accounts.application import audit
from apps.common.exceptions import DomainError
from apps.portal.infrastructure.models import ShareLink
from apps.reporting.application.use_cases import assert_manager_of
from apps.reporting.infrastructure.models import Report, ReportKind, ReportStatus

MAX_FAILURES = 5
ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'     # sans 0/O/1/I : le code est dicté au téléphone
ALLOWED = {'PDF', 'DOCX'}
DENIED = DomainError("Lien ou code d'accès invalide, expiré ou révoqué.", 'portal_denied', status_code=403)   # message unique : pas d'énumération


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_code() -> str:
    return ''.join(secrets.choice(ALPHABET) for _ in range(8))


def portal_url(token: str) -> str:
    return f'{settings.FRONTEND_URL}/portail/{token}'


def create_share(report: Report, *, actor, request, email: str, name: str = '', days: int = 14, formats=None, max_downloads: int = 10,
                 encrypt_pdf: bool = True, note: str = '') -> tuple[ShareLink, str, str]:
    """Retourne (partage, jeton, code) : jeton et code ne sont visibles qu'ici, une seule fois."""
    assert_manager_of(actor, report.mission)
    if report.status != ReportStatus.PUBLISHED:
        raise DomainError('Seule une édition publiée peut être partagée.', 'not_published')
    formats = [f.upper() for f in (formats or ['PDF'])]
    if not set(formats) <= ALLOWED or not formats:
        raise DomainError('Formats autorisés : PDF, DOCX.', 'invalid_formats', status_code=400)
    if not 1 <= days <= 90:
        raise DomainError("La durée de validité va de 1 à 90 jours.", 'invalid_duration', status_code=400)
    token, code = secrets.token_urlsafe(32), new_code()
    share = ShareLink.objects.create(
        report=report, recipient_email=email.strip().lower(), recipient_name=name, token_hash=_hash(token), code_hash=make_password(code),
        formats=formats, encrypt_pdf=encrypt_pdf, expires_at=timezone.now() + timedelta(days=days),
        max_downloads=max(1, min(max_downloads, 100)), note=note, created_by=actor)
    audit.record('SHARE_CREATE', actor=actor, request=request, obj=share, after={'report': str(report.pk), 'to': share.recipient_email, 'formats': formats, 'expires_at': share.expires_at.isoformat()})
    send_mail("RISE'ING — un rapport est disponible", f"Bonjour {name or ''},\n\nUn rapport vous a été partagé (valable jusqu'au {share.expires_at:%d/%m/%Y}).\n"
              f"Lien : {portal_url(token)}\n\nLe code d'accès vous est communiqué séparément par {actor.get_full_name() or actor.email}.\n",
              settings.DEFAULT_FROM_EMAIL, [share.recipient_email])
    return share, token, code


def revoke(share: ShareLink, *, actor, request):
    assert_manager_of(actor, share.report.mission)
    if share.revoked_at is None:
        share.revoked_at = timezone.now()
        share.save(update_fields=['revoked_at', 'updated_at'])
        audit.record('SHARE_REVOKE', actor=actor, request=request, obj=share)


def regenerate_code(share: ShareLink, *, actor, request) -> str:
    assert_manager_of(actor, share.report.mission)
    code = new_code()
    share.code_hash, share.failed_attempts, share.locked_at = make_password(code), 0, None
    share.save(update_fields=['code_hash', 'failed_attempts', 'locked_at', 'updated_at'])
    audit.record('SHARE_CODE_RESET', actor=actor, request=request, obj=share)
    return code


def _authenticate(token: str, code: str, request) -> ShareLink:
    share = ShareLink.objects.select_related('report__mission', 'report__mission_site__site').filter(token_hash=_hash(token or '')).first()
    if share is None:
        audit.record('PORTAL_OPEN_FAILED', request=request, object_type='ShareLink', object_id='unknown')
        raise DENIED
    now = timezone.now()
    if share.revoked_at or share.locked_at or share.expires_at <= now or share.report.status != ReportStatus.PUBLISHED:
        audit.record('PORTAL_OPEN_FAILED', request=request, obj=share, after={'reason': 'unavailable'})
        raise DENIED
    if not check_password((code or '').strip().upper(), share.code_hash):
        share.failed_attempts += 1
        if share.failed_attempts >= MAX_FAILURES:
            share.locked_at = now
        share.save(update_fields=['failed_attempts', 'locked_at', 'updated_at'])
        audit.record('PORTAL_OPEN_FAILED', request=request, obj=share, after={'reason': 'bad_code', 'locked': bool(share.locked_at)})
        raise DENIED
    return share


def describe(share: ShareLink) -> dict:
    r = share.report
    return {'title': r.title or ('Synthèse de groupe' if r.kind == ReportKind.GROUP else 'Rapport de site'), 'reference': r.mission.reference,
            'site': r.mission_site.site.name if r.mission_site_id else None, 'kind': r.kind, 'edition': r.version_no, 'is_partial': r.is_partial,
            'published_at': r.published_at, 'formats': share.formats, 'encrypted_pdf': share.encrypt_pdf, 'expires_at': share.expires_at,
            'downloads_left': max(0, share.max_downloads - share.downloads), 'recipient': share.recipient_name or share.recipient_email}


def open_share(token: str, code: str, request) -> dict:
    share = _authenticate(token, code, request)
    share.failed_attempts, share.last_access_at = 0, timezone.now()
    share.save(update_fields=['failed_attempts', 'last_access_at', 'updated_at'])
    audit.record('PORTAL_OPEN', request=request, obj=share)
    return describe(share)


def _encrypt_pdf(data: bytes, password: str) -> bytes:
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
    w.encrypt(password, algorithm='AES-256')
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def download(token: str, code: str, fmt: str, request) -> tuple[bytes, str, str]:
    """Retourne (octets, type MIME, nom). Un téléchargement est décompté ; le PDF est chiffré avec le code d'accès."""
    share = _authenticate(token, code, request)
    fmt = (fmt or 'PDF').upper()
    if fmt not in share.formats:
        raise DomainError("Ce format n'est pas inclus dans le partage.", 'format_not_shared', status_code=404)
    if share.downloads >= share.max_downloads:
        raise DomainError('Le nombre de téléchargements autorisés est atteint : demandez un nouveau partage.', 'downloads_exhausted', status_code=403)
    f = share.report.files.filter(format=fmt).order_by('-created_at').first()      # fichiers figés à la publication (preuves restreintes déjà exclues)
    if f is None:
        raise DomainError('Fichier introuvable.', 'not_found', status_code=404)
    with f.file.open('rb') as fh:
        data = fh.read()
    if fmt == 'PDF':
        mime = 'application/pdf'
        if share.encrypt_pdf:
            data = _encrypt_pdf(data, (code or '').strip().upper())
    else:
        mime = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    r = share.report
    name = f"{r.mission.reference}-{'GROUPE' if r.kind == ReportKind.GROUP else r.mission_site.site.permanent_code}-ed{r.version_no}.{fmt.lower()}"
    share.downloads += 1
    share.last_access_at = timezone.now()
    share.save(update_fields=['downloads', 'last_access_at', 'updated_at'])
    audit.record('PORTAL_DOWNLOAD', request=request, obj=share, after={'format': fmt, 'sha256': f.sha256, 'encrypted': fmt == 'PDF' and share.encrypt_pdf})
    return data, mime, name

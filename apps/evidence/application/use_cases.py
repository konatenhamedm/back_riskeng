import hashlib
import uuid

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction

from apps.accounts.application import audit
from apps.common.exceptions import DomainError
from apps.evidence.domain import filetypes
from apps.evidence.infrastructure import scanner
from apps.evidence.infrastructure.models import Evidence
from apps.inspections.application.use_cases import assert_can_edit
from apps.inspections.infrastructure.models import Control, Zone
from apps.missions.application.access import can_manage_mission
from apps.missions.infrastructure.models import MissionSite


def _check_controls(ms: MissionSite, controls) -> list[Control]:
    controls = list(controls)
    if any(c.mission_site_id != ms.pk for c in controls):
        raise DomainError("Une preuve ne peut concerner que des contrôles du même dossier.", 'control_other_site', status_code=400)
    return controls


def _check_zone(ms: MissionSite, zone):
    if zone is not None and zone.mission_site_id != ms.pk:
        raise DomainError('Cette zone appartient à un autre dossier.', 'zone_other_site', status_code=400)


class UploadEvidenceUseCase:
    """Dépôt d'une preuve. Rejouable : le même `client_uuid` renvoie la même preuve (R03), sans doublon,
    et rattache les contrôles éventuellement manquants."""

    def execute(self, *, actor, ms: MissionSite, upload, kind, caption='', zone=None, is_restricted=False, controls=(), client_uuid=None,
                taken_at=None, request=None) -> tuple[Evidence, bool]:
        assert_can_edit(actor, ms)
        controls = _check_controls(ms, controls)
        _check_zone(ms, zone)
        if client_uuid:
            existing = Evidence.objects.filter(client_uuid=client_uuid).first()
            if existing:
                return self._replay(existing, actor, ms, controls), False
        if upload.size > settings.UPLOAD_MAX_BYTES:
            raise DomainError(f'Fichier trop volumineux (max {settings.UPLOAD_MAX_BYTES // (1024 * 1024)} Mo).', 'file_too_large', status_code=413)
        content = upload.read()
        mime = filetypes.sniff(content[:32])
        if mime is None:
            raise DomainError('Type de fichier non autorisé (JPEG, PNG, WebP, HEIC ou PDF).', 'invalid_file_type', status_code=400)
        ext = '.' + (upload.name.rsplit('.', 1)[-1].lower() if '.' in upload.name else '')
        if ext not in filetypes.ALLOWED[mime]:
            raise DomainError("L'extension du fichier ne correspond pas à son contenu.", 'extension_mismatch', status_code=400)
        if scanner.scan(content) != 'CLEAN':
            raise DomainError('Fichier refusé par l’analyse de sécurité.', 'infected_file', status_code=422)
        try:
            with transaction.atomic():
                ev = Evidence(mission_site=ms, original_name=upload.name[:255], mime=mime, size=len(content), sha256=hashlib.sha256(content).hexdigest(),
                              kind=kind, caption=caption, zone=zone, author=actor, taken_at=taken_at, is_restricted=is_restricted, client_uuid=client_uuid,
                              scan_status='CLEAN')
                ev.file.save(f'{uuid.uuid4().hex}{filetypes.extension_for(mime)}', ContentFile(content), save=False)
                ev.save()
                ev.controls.set(controls)
        except IntegrityError:  # envoi concurrent du même client_uuid
            ev = Evidence.objects.get(client_uuid=client_uuid)
            return self._replay(ev, actor, ms, controls), False
        return ev, True

    @staticmethod
    def _replay(ev: Evidence, actor, ms, controls) -> Evidence:
        if ev.mission_site_id != ms.pk or ev.author_id != actor.pk:
            raise DomainError('Identifiant déjà utilisé pour une autre preuve.', 'client_uuid_conflict', status_code=409)
        if controls:
            ev.controls.add(*controls)
        return ev


class UpdateEvidenceUseCase:
    @transaction.atomic
    def execute(self, ev: Evidence, *, actor, request=None, **fields) -> Evidence:
        assert_can_edit(actor, ev.mission_site)
        if 'zone' in fields:
            _check_zone(ev.mission_site, fields['zone'])
        controls = fields.pop('controls', None)
        for k, v in fields.items():
            setattr(ev, k, v)
        ev.save()
        if controls is not None:
            ev.controls.set(_check_controls(ev.mission_site, controls))
        return ev


class DeleteEvidenceUseCase:
    @transaction.atomic
    def execute(self, ev: Evidence, *, actor, request=None):
        assert_can_edit(actor, ev.mission_site)
        if ev.author_id != actor.pk and not can_manage_mission(actor, ev.mission_site.mission):
            raise DomainError("Seul l'auteur ou le responsable peut supprimer cette preuve.", 'forbidden', status_code=403)
        audit.record(audit.Action.VALUE_EDIT, actor=actor, request=request, obj=ev, before={'evidence': ev.original_name}, after=None)
        ev.file.delete(save=False)
        ev.delete()

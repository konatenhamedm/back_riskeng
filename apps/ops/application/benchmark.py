"""Mesure du temps de génération d'un rapport (CdC §6 : « temps de génération d'un rapport de cinq sites et conditions de mesure »).

Conditions : jeu synthétique de 5 établissements × 160 contrôles (= 800 lignes), ~70 % appréciés, N photos par site (JPEG 1600×1200), bâtiments chiffrés,
actions et un scénario par site ; rapports de site publiés (Word + PDF) puis synthèse du groupe. Les données créées sont supprimées à la fin."""
import io
import random
import time
import uuid
from datetime import date

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageDraw

from apps.accounts.models import User
from apps.common.roles import Role
from apps.directory.infrastructure.models import Organization, Site
from apps.evidence.application.use_cases import UploadEvidenceUseCase
from apps.inspections.application.use_cases import generate_controls
from apps.inspections.infrastructure.models import Control
from apps.missions.application.use_cases import AddSiteToMissionUseCase, CreateMissionUseCase
from apps.missions.infrastructure.models import Mission, MissionSite
from apps.quality.application import queries as quality
from apps.questionnaires.application.use_cases import PublishVersionUseCase
from apps.questionnaires.infrastructure.models import ActivityModule, Question, QuestionnaireVersion, Theme
from apps.reporting.application import use_cases as ru
from apps.reporting.infrastructure.models import ReportKind


def _jpeg(seed: int) -> bytes:
    rnd = random.Random(seed)
    img = Image.new('RGB', (1600, 1200), (rnd.randint(40, 200), rnd.randint(40, 200), rnd.randint(40, 200)))
    d = ImageDraw.Draw(img)
    for _ in range(120):
        x, y = rnd.randint(0, 1500), rnd.randint(0, 1100)
        d.rectangle((x, y, x + rnd.randint(10, 200), y + rnd.randint(10, 200)), fill=(rnd.randint(0, 255), rnd.randint(0, 255), rnd.randint(0, 255)))
    out = io.BytesIO()
    img.save(out, 'JPEG', quality=82)
    return out.getvalue()


def run_benchmark(*, sites: int = 5, questions: int = 160, photos_per_site: int = 6, keep: bool = False) -> dict:
    tag = uuid.uuid4().hex[:6]
    t = {}
    created = {'users': [], 'orgs': [], 'sites': [], 'mission': None, 'version': None}
    rev = User.objects.create_user(f'bench-rev-{tag}@riseing.test', 'Bench-Pass-123456', first_name='Bench', last_name='Rev', role=Role.REVIEWER, can_sign_technical_opinion=True)
    eng = User.objects.create_user(f'bench-eng-{tag}@riseing.test', 'Bench-Pass-123456', first_name='Bench', last_name='Eng', role=Role.ENGINEER)
    created['users'] = [rev, eng]
    org = Organization.objects.create(name=f'Client bench {tag}')
    created['orgs'] = [org]
    themes = [Theme.objects.create(code=f'B{tag}{i}', label=f'Thème bench {i + 1}', order=i + 1) for i in range(8)]
    module = ActivityModule.objects.create(code=f'BM{tag}', label=f'Module bench {tag}')
    v = QuestionnaireVersion.objects.create(name=f'Bench {tag}', version_no=(QuestionnaireVersion.objects.order_by('-version_no').values_list('version_no', flat=True).first() or 0) + 1)
    Question.objects.bulk_create([Question(version=v, code=f'BQ-{i + 1:03d}', theme=themes[i % 8], module=module if i % 5 == 4 else None, label=f'Question de benchmark {i + 1} ?', order=i, allowed_modes=[]) for i in range(questions)])
    PublishVersionUseCase().execute(v)
    created['version'] = v
    mission = CreateMissionUseCase().execute(object=f'Benchmark {tag}', mandant=org, insured=org, start_date=date(2027, 1, 15), end_date=date(2027, 3, 31), manager=rev)
    created['mission'] = mission
    mss = []
    t0 = time.time()
    for i in range(sites):
        site = Site.objects.create(name=f'Établissement bench {i + 1}', permanent_code=f'BENCH-{tag}-{i}', city='Abidjan', activity='Agro-industrie')
        created['sites'].append(site)
        ms = AddSiteToMissionUseCase().execute(mission, site=site, engineer=eng, questionnaire_version=v, activity_modules=[module])
        MissionSite.objects.filter(pk=ms.pk).update(status='IN_PROGRESS')
        ms.refresh_from_db()
        generate_controls(ms)
        ids = list(Control.objects.filter(mission_site=ms).values_list('pk', flat=True))
        for rating, share in (('SATISFACTORY', 0.5), ('TO_IMPROVE', 0.1), ('INSUFFICIENT', 0.06), ('NOT_APPLICABLE', 0.04)):
            chunk = [ids.pop() for _ in range(min(int(questions * share), len(ids)))]
            Control.objects.filter(pk__in=chunk).update(rating=rating, verification_mode='DIRECT_OBSERVATION', finding='Constat de benchmark', assessed_on=timezone.localdate(), engineer=eng,
                                                         na_reason='Sans objet' if rating == 'NOT_APPLICABLE' else '', priority='P3' if rating in ('TO_IMPROVE', 'INSUFFICIENT') else '')
        first = list(Control.objects.filter(mission_site=ms, rating='SATISFACTORY')[:photos_per_site])
        for k in range(photos_per_site):
            UploadEvidenceUseCase().execute(actor=eng, ms=MissionSite.objects.get(pk=ms.pk), upload=SimpleUploadedFile(f'photo{k}.jpg', _jpeg(i * 100 + k), content_type='image/jpeg'),
                                            kind='DIRECT_OBSERVATION', caption=f'Photo {k + 1} du site {i + 1}', controls=[first[k % len(first)]] if first else [])
        from apps.valuation.infrastructure.models import Building
        Building.objects.create(mission_site=ms, name='Bâtiment principal', retained_surface_m2=1000 + i * 100, unit_rebuild_cost=200000, ancillary_costs=5000000)
        mss.append(ms)
    t['dataset_seconds'] = round(time.time() - t0, 2)
    for ms in mss:
        MissionSite.objects.filter(pk=ms.pk).update(status='VALIDATED')

    site_times = []
    for ms in mss:
        ms.refresh_from_db()
        r = ru.CreateReportUseCase().execute(actor=rev, kind=ReportKind.SITE, mission_site=ms)
        t0 = time.time()
        r.snapshot = ru.build_snapshot(r)
        t_snap = time.time() - t0
        t0 = time.time()
        docx = ru.render(r, 'DOCX')
        t_docx = time.time() - t0
        t0 = time.time()
        pdf = ru.render(r, 'PDF')
        t_pdf = time.time() - t0
        t0 = time.time()
        r.save()
        pub = ru.PublishReportUseCase().execute(r, actor=rev)
        t_pub = time.time() - t0
        site_times.append({'snapshot': round(t_snap, 2), 'docx': round(t_docx, 2), 'pdf': round(t_pdf, 2), 'publish_both_formats': round(t_pub, 2), 'docx_bytes': len(docx), 'pdf_bytes': len(pdf), 'edition': pub.version_no})
    t['site_reports'] = site_times
    g = ru.CreateReportUseCase().execute(actor=rev, kind=ReportKind.GROUP, mission=mission)
    t0 = time.time()
    g.snapshot = ru.build_snapshot(g)
    t_gs = time.time() - t0
    t0 = time.time()
    gp = len(ru.render(g, 'PDF'))
    gd = len(ru.render(g, 'DOCX'))
    t_gr = time.time() - t0
    t0 = time.time()
    gpub = ru.PublishReportUseCase().execute(g, actor=rev)
    t_gpub = time.time() - t0
    t['group_report'] = {'snapshot': round(t_gs, 2), 'render_docx_and_pdf': round(t_gr, 2), 'publish_both_formats': round(t_gpub, 2), 'pdf_bytes': gp, 'docx_bytes': gd, 'is_partial': gpub.is_partial}
    t0 = time.time()
    quality.dashboard(rev, quality.Filters())
    t['dashboard_seconds'] = round(time.time() - t0, 2)
    t0 = time.time()
    quality.anomalies(rev, quality.Filters())
    t['anomalies_seconds'] = round(time.time() - t0, 2)
    t['total_report_seconds'] = round(sum(s['publish_both_formats'] + s['snapshot'] for s in site_times) + t_gs + t_gpub, 2)
    t['volumetry'] = {'sites': sites, 'controls': Control.objects.filter(mission_site__mission=mission).count(), 'photos': sites * photos_per_site}
    if not keep:
        cleanup(created)
    return t


def cleanup(created: dict):
    from apps.evidence.infrastructure.models import Evidence
    from apps.reporting.infrastructure.models import Report, ReportFile
    mission: Mission = created['mission']
    for rf in ReportFile.objects.filter(report__mission=mission):
        rf.file.delete(save=False)
    for e in Evidence.objects.filter(mission_site__mission=mission):
        e.file.delete(save=False)
    with transaction.atomic():
        Report.objects.filter(mission=mission).delete()
        mission.delete()
        for s in created['sites']:
            s.delete()
        created['version'].delete()
        for o in created['orgs']:
            o.delete()
        for u in created['users']:
            u.delete()

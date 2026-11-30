import io

from docx import Document as DocxDocument
from pypdf import PdfReader

from apps.inspections.tests.helpers import FieldBase, jpeg
from apps.missions.infrastructure.models import SiteStatus

R = '/api/v1/reporting'


def docx_text(data: bytes) -> str:
    d = DocxDocument(io.BytesIO(data))
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            parts += [c.text for c in row.cells]
    for s in d.sections:
        parts += [p.text for p in s.header.paragraphs] + [p.text for p in s.footer.paragraphs]
    return '\n'.join(parts)


def docx_images(data: bytes) -> int:
    return len(DocxDocument(io.BytesIO(data)).inline_shapes)


def pdf_text(data: bytes) -> str:
    return '\n'.join(p.extract_text() or '' for p in PdfReader(io.BytesIO(data)).pages)


def pdf_images(data: bytes) -> int:
    return sum(len(p.images) for p in PdfReader(io.BytesIO(data)).pages)


def png(color=(20, 90, 140)) -> io.BytesIO:
    from PIL import Image
    b = io.BytesIO()
    Image.new('RGB', (200, 120), color).save(b, 'PNG')
    b.seek(0)
    b.name = 'cachet.png'
    return b


class ReportBase(FieldBase):
    """Plusieurs dossiers d'une même mission, pilotés jusqu'à « Validé »."""

    def setUp(self):
        super().setUp()
        self.sites = [self.ms, self.other]
        self.engineers = {self.ms.pk: self.e1, self.other.pk: self.e2}

    def more_sites(self, n):
        for i in range(n):
            e = self.e1 if i % 2 == 0 else self.e2
            ms = self.make_dossier(f'Site extra {i + 1}', e)
            self.start(ms, e)
            self.sites.append(ms)
            self.engineers[ms.pk] = e

    def fill(self, ms, *, surface='1000', photo_caption='Centrale incendie', restricted_caption=None):
        """Données minimales : un contrôle documenté (avec photo), un bâtiment chiffré, un constat insuffisant avec action."""
        self.as_user(self.engineers[ms.pk])
        v = self.client.post(f'/api/v1/mission-sites/{ms.pk}/visits/', {'visited_on': '2027-01-20', 'restrictions': 'Toiture inaccessible', 'participants': [{'name': 'M. Diallo', 'function': 'Directeur'}]}, format='json')
        assert v.status_code == 201, v.data
        cs = {c['code']: c for c in self.controls(ms)}
        c1, c2 = cs['INC-01'], cs['INC-02']
        r = self.patch(c1, rating='SATISFACTORY', verification_mode='DIRECT_OBSERVATION', finding='Détection conforme')
        assert r.status_code == 200, r.data
        up = self.upload([c1['id']], ms=ms, f=jpeg('p1.jpg'), caption=photo_caption)
        assert up.status_code == 201, up.data
        if restricted_caption:
            up2 = self.upload([c1['id']], ms=ms, f=jpeg('p2.jpg', (80, 60)), caption=restricted_caption, is_restricted='true')
            assert up2.status_code == 201, up2.data
        r = self.patch(c2, rating='INSUFFICIENT', priority='P2', verification_mode='DIRECT_OBSERVATION', finding='Extincteurs périmés')
        assert r.status_code == 200, r.data
        a = self.client.post('/api/v1/actions/', {'mission_site': str(ms.pk), 'expected_result': 'Remplacer les extincteurs', 'controls': [c2['id']], 'responsible': 'Maintenance', 'budget_fcfa': '750000'}, format='json')
        assert a.status_code == 201, a.data
        b = self.client.post('/api/v1/valuation/buildings/', {'mission_site': str(ms.pk), 'name': 'Entrepôt', 'retained_surface_m2': surface, 'unit_rebuild_cost': '200000', 'ancillary_costs': '5000000'}, format='json')
        assert b.status_code == 201, b.data
        self.client.patch(f'/api/v1/valuation/capitals/BUILDING/?mission_site={ms.pk}', {'declared': '180000000'}, format='json')
        return a.data

    def validate(self, ms):
        self.as_user(self.engineers[ms.pk])
        assert self.client.post(f'/api/v1/mission-sites/{ms.pk}/transition/', {'target': 'SUBMITTED'}, format='json').status_code == 200
        self.as_user(self.rev)
        r = self.client.post(f'/api/v1/mission-sites/{ms.pk}/transition/', {'target': 'VALIDATED'}, format='json')
        assert r.status_code == 200, r.data

    def new_report(self, ms, user=None, **body):
        if user:
            self.as_user(user)
        r = self.client.post(f'{R}/reports/', {'kind': 'SITE', 'mission_site': str(ms.pk), 'cutoff_date': '2027-02-15', **body}, format='json')
        assert r.status_code == 201, r.data
        return r.data

    def publish(self, report_id, user=None):
        if user:
            self.as_user(user)
        return self.client.post(f'{R}/reports/{report_id}/publish/')

    def publish_site(self, ms, **fill_kw):
        self.fill(ms, **fill_kw)
        self.validate(ms)
        rep = self.new_report(ms, self.rev)
        r = self.publish(rep['id'])
        assert r.status_code == 200, r.data
        return r.data

    def download(self, report_id, fmt):
        r = self.client.get(f'{R}/reports/{report_id}/download/', {'fmt': fmt})
        assert r.status_code == 200, getattr(r, 'data', r.content[:200])
        return b''.join(r.streaming_content) if r.streaming else r.content

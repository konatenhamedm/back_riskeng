import io
from datetime import date
import uuid

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.common.roles import Role
from apps.directory.infrastructure.models import Organization, Site
from apps.missions.application.use_cases import AddSiteToMissionUseCase, CreateMissionUseCase
from apps.questionnaires.application.use_cases import PublishVersionUseCase
from apps.questionnaires.infrastructure.models import Question, QuestionnaireVersion, Theme

PWD = 'Mot-de-passe-solide-1'


def mk(email, role, **kw):
    return User.objects.create_user(email, PWD, first_name=email.split('@')[0], last_name='T', role=role, **kw)


def jpeg(name='photo.jpg', size=(64, 48)) -> SimpleUploadedFile:
    buf = io.BytesIO()
    Image.new('RGB', size, (200, 30, 30)).save(buf, 'JPEG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/jpeg')


class FieldBase(APITestCase):
    """Dossier en cours de visite : 2 ingénieurs, 1 responsable habilité, 1 admin, catalogue de 3 questions."""

    def setUp(self):
        cache.clear()
        self.admin = mk('admin@r.test', Role.ADMIN)
        self.rev = mk('rev@r.test', Role.REVIEWER, can_sign_technical_opinion=True)
        self.e1, self.e2 = mk('e1@r.test', Role.ENGINEER), mk('e2@r.test', Role.ENGINEER)
        org = Organization.objects.create(name='Client')
        theme_inc, theme_ele = Theme.objects.create(code='INC', label='Incendie', order=1), Theme.objects.create(code='ELE', label='Électricité', order=2)
        v = QuestionnaireVersion.objects.create(name='Cat', version_no=1)
        Question.objects.create(version=v, code='INC-01', theme=theme_inc, label='Détection ?', order=1, allowed_modes=['DIRECT_OBSERVATION', 'DOCUMENTED_TEST'])
        Question.objects.create(version=v, code='INC-02', theme=theme_inc, label='Extincteurs ?', order=2, allowed_modes=['MAINTENANCE_DECLARATION', 'DIRECT_OBSERVATION'])
        Question.objects.create(version=v, code='ELE-01', theme=theme_ele, label='Thermographie ?', order=1, allowed_modes=['DOCUMENTED_TEST'])
        PublishVersionUseCase().execute(v)
        self.mission = CreateMissionUseCase().execute(object='M', mandant=org, insured=org, start_date=date(2027, 1, 15), end_date=date(2027, 3, 1), manager=self.rev)
        self.ms = self.make_dossier('Site A', self.e1)
        self.other = self.make_dossier('Site B', self.e2)
        self.start(self.ms, self.e1)
        self.start(self.other, self.e2)

    def make_dossier(self, name, engineer):
        return AddSiteToMissionUseCase().execute(self.mission, site=Site.objects.create(name=name, permanent_code=f'S-{name}'), engineer=engineer)

    def as_user(self, user):
        r = self.client.post('/api/v1/auth/login/', {'email': user.email, 'password': PWD}, format='json')
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")

    def start(self, ms, engineer):
        self.as_user(engineer)
        r = self.client.post(f'/api/v1/mission-sites/{ms.pk}/transition/', {'target': 'IN_PROGRESS'}, format='json')
        assert r.status_code == 200, r.data

    def controls(self, ms=None, **q):
        r = self.client.get('/api/v1/inspection/controls/', {'mission_site': str((ms or self.ms).pk), **q})
        assert r.status_code == 200, r.data
        return r.data

    def control(self, code, ms=None):
        return next(c for c in self.controls(ms) if c['code'] == code)

    def patch(self, c, **body):
        return self.client.patch(f"/api/v1/inspection/controls/{c['id']}/", {'version': c['version'], **body}, format='json')

    def upload(self, control_ids=(), client_uuid=None, ms=None, f=None, **extra):
        body = {'mission_site': str((ms or self.ms).pk), 'file': f or jpeg(), 'client_uuid': str(client_uuid or uuid.uuid4()), **extra}
        if control_ids:
            body['controls'] = [str(i) for i in control_ids]
        return self.client.post('/api/v1/evidence/', body, format='multipart')

from django.core.cache import cache
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.common.roles import Role
from apps.directory.infrastructure.models import Organization
from apps.questionnaires.infrastructure.models import ActivityModule, Question, QuestionnaireVersion, Theme

PWD = 'Mot-de-passe-solide-1'


def mk(email, role, **kw):
    return User.objects.create_user(email, PWD, first_name=email.split('@')[0], last_name='T', role=role, **kw)


class CatalogueTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.admin, self.rev, self.eng = mk('a@r.test', Role.ADMIN), mk('r@r.test', Role.REVIEWER), mk('e@r.test', Role.ENGINEER)
        self.theme = Theme.objects.create(code='INC', label='Incendie', order=1)
        self.module = ActivityModule.objects.create(code='FROID', label='Chaîne du froid')

    def as_user(self, u):
        r = self.client.post('/api/v1/auth/login/', {'email': u.email, 'password': PWD}, format='json')
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")

    def new_version(self):
        self.as_user(self.admin)
        return self.client.post('/api/v1/catalogue/versions/', {'name': 'Catalogue 2027'}, format='json').data

    def add_q(self, v, code='INC-01', **kw):
        return self.client.post('/api/v1/catalogue/questions/', {'version': v['id'], 'code': code, 'theme': str(self.theme.pk), 'label': 'Détection incendie ?',
                                                                 'allowed_modes': ['DIRECT_OBSERVATION'], **kw}, format='json')

    def test_only_admin_writes_everyone_reads(self):
        v = self.new_version()
        self.as_user(self.eng)
        self.assertEqual(self.client.get('/api/v1/catalogue/versions/').status_code, 200)
        self.assertEqual(self.client.post('/api/v1/catalogue/versions/', {'name': 'x'}, format='json').status_code, 403)
        self.as_user(self.rev)
        self.assertEqual(self.client.post('/api/v1/catalogue/questions/', {'version': v['id']}, format='json').status_code, 403)

    def test_draft_publish_lock_and_new_draft_copy(self):
        v = self.new_version()
        self.assertEqual(v['version_no'], 1)
        self.assertEqual(self.add_q(v).status_code, 201)
        self.assertEqual(self.add_q(v).status_code, 400)  # code en doublon dans la version
        self.assertEqual(self.client.post(f"/api/v1/catalogue/versions/{v['id']}/publish/").data['status'], 'PUBLISHED')
        self.assertEqual(self.add_q(v, 'INC-02').status_code, 409)  # version publiée : verrouillée
        qid = Question.objects.get().pk
        self.assertEqual(self.client.patch(f'/api/v1/catalogue/questions/{qid}/', {'label': 'x'}, format='json').status_code, 409)
        self.assertEqual(self.client.delete(f'/api/v1/catalogue/questions/{qid}/').status_code, 409)
        d = self.client.post('/api/v1/catalogue/versions/', {'name': 'Catalogue 2027 bis', 'copy_from': v['id']}, format='json').data
        self.assertEqual((d['version_no'], d['question_count']), (2, 1))
        self.assertEqual(self.add_q(d, 'INC-02').status_code, 201)
        self.assertEqual(QuestionnaireVersion.objects.get(pk=v['id']).questions.count(), 1)  # l'ancienne version est intacte

    def test_cannot_publish_empty_version(self):
        v = self.new_version()
        self.assertEqual(self.client.post(f"/api/v1/catalogue/versions/{v['id']}/publish/").status_code, 422)

    def test_invalid_verification_mode_rejected(self):
        v = self.new_version()
        self.assertEqual(self.add_q(v, allowed_modes=['MAGIE']).status_code, 400)


class FreezeTests(CatalogueTests):
    """Version figée par dossier ; une modification du catalogue ne s'applique qu'aux nouveaux dossiers."""

    def setUp(self):
        super().setUp()
        self.org = Organization.objects.create(name='Client')

    def publish(self, codes, module=None):
        v = self.new_version() if not QuestionnaireVersion.objects.exists() else self.client.post(
            '/api/v1/catalogue/versions/', {'name': 'Cat', 'copy_from': str(QuestionnaireVersion.objects.first().pk)}, format='json').data
        for c in codes:
            self.add_q(v, c, **({'module': str(module.pk)} if module else {}))
        self.client.post(f"/api/v1/catalogue/versions/{v['id']}/publish/")
        return v

    def dossier(self, site_name, **extra):
        self.as_user(self.rev)
        m = self.client.post('/api/v1/missions/', {'object': 'M', 'mandant': str(self.org.pk), 'insured': str(self.org.pk), 'start_date': '2027-01-15',
                                                   'end_date': '2027-02-15', 'manager': self.rev.pk}, format='json').data
        site = self.client.post('/api/v1/directory/sites/', {'name': site_name}, format='json').data
        return self.client.post(f"/api/v1/missions/{m['id']}/sites/", {'site_id': site['id'], 'engineer': self.eng.pk, **extra}, format='json').data

    def test_dossier_keeps_its_frozen_version(self):
        v1 = self.publish(['INC-01'])
        d1 = self.dossier('A')
        self.assertEqual(str(d1['questionnaire_version']), v1['id'])
        self.as_user(self.admin)
        v2 = self.publish(['INC-02'])  # nouvelle version = INC-01 copiée + INC-02
        d2 = self.dossier('B')
        self.assertEqual(str(d2['questionnaire_version']), v2['id'])
        self.assertEqual((d1['question_count'], d2['question_count']), (1, 2))
        self.as_user(self.eng)
        codes = [q['code'] for q in self.client.get(f"/api/v1/mission-sites/{d1['id']}/questions/").data]
        self.assertEqual(codes, ['INC-01'])

    def test_modules_select_applicable_questions(self):
        self.publish(['COM-01'])
        v = self.client.post('/api/v1/catalogue/versions/', {'name': 'Cat', 'copy_from': str(QuestionnaireVersion.objects.first().pk)}, format='json').data
        self.add_q(v, 'FRO-01', module=str(self.module.pk))
        self.client.post(f"/api/v1/catalogue/versions/{v['id']}/publish/")
        d = self.dossier('C')
        self.assertEqual(d['question_count'], 1)  # commune seulement
        r = self.client.patch(f"/api/v1/mission-sites/{d['id']}/", {'activity_modules': [str(self.module.pk)]}, format='json')
        self.assertEqual(r.data['question_count'], 2)

    def test_questionnaire_frozen_once_visit_starts_and_draft_not_assignable(self):
        v = self.publish(['INC-01'])
        d = self.dossier('D')
        self.as_user(self.admin)
        draft = self.client.post('/api/v1/catalogue/versions/', {'name': 'Brouillon'}, format='json').data
        self.as_user(self.rev)
        url = f"/api/v1/mission-sites/{d['id']}/"
        self.assertEqual(self.client.patch(url, {'questionnaire_version': draft['id']}, format='json').status_code, 400)
        self.as_user(self.eng)
        self.client.post(url + 'transition/', {'target': 'IN_PROGRESS'}, format='json')
        self.as_user(self.rev)
        self.assertEqual(self.client.patch(url, {'questionnaire_version': v['id']}, format='json').status_code, 422)

    def test_start_requires_a_questionnaire(self):
        d = self.dossier('E')  # aucune version publiée
        self.assertIsNone(d['questionnaire_version'])
        self.as_user(self.eng)
        r = self.client.post(f"/api/v1/mission-sites/{d['id']}/transition/", {'target': 'IN_PROGRESS'}, format='json')
        self.assertEqual(r.data['code'], 'no_questionnaire')

    def test_duplicate_campaign_uses_latest_version(self):
        self.publish(['INC-01'])
        d = self.dossier('F')
        self.as_user(self.admin)
        v2 = self.publish(['INC-02'])
        self.as_user(self.rev)
        new = self.client.post(f"/api/v1/missions/{d['mission']}/duplicate/", {'start_date': '2028-01-10', 'end_date': '2028-02-10'}, format='json').data
        sites = self.client.get(f"/api/v1/missions/{new['id']}/sites/").data
        self.assertEqual(str(sites[0]['questionnaire_version']), v2['id'])

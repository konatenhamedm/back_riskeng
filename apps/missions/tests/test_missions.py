from datetime import date

from django.core.cache import cache
from rest_framework.test import APITestCase

from apps.accounts.models import AuditLog, User
from apps.common.roles import Role
from apps.directory.infrastructure.models import Organization, Site
from apps.missions.infrastructure.models import Mission, MissionSite, PriorityScale
from apps.questionnaires.infrastructure.models import Question, QuestionnaireVersion, Theme
from apps.questionnaires.application.use_cases import PublishVersionUseCase

PWD = 'Mot-de-passe-solide-1'


def mk(email, role, **kw):
    return User.objects.create_user(email, PWD, first_name=email.split('@')[0], last_name='T', role=role, **kw)


class Base(APITestCase):
    def setUp(self):
        cache.clear()
        self.admin = mk('admin@r.test', Role.ADMIN)
        self.rev = mk('rev@r.test', Role.REVIEWER, can_sign_technical_opinion=True)
        self.rev2 = mk('rev2@r.test', Role.REVIEWER)
        self.e1 = mk('e1@r.test', Role.ENGINEER)
        self.e2 = mk('e2@r.test', Role.ENGINEER)
        self.client_org = Organization.objects.create(name='GNA Assurances')
        self.group = Organization.objects.create(name='Groupe YESHI')
        theme = Theme.objects.create(code='INC', label='Incendie')
        v = QuestionnaireVersion.objects.create(name='Catalogue', version_no=1)
        Question.objects.create(version=v, code='INC-01', theme=theme, label='Extincteurs vérifiés ?')
        self.version = PublishVersionUseCase().execute(v)

    def as_user(self, user):
        r = self.client.post('/api/v1/auth/login/', {'email': user.email, 'password': PWD}, format='json')
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")

    def make_site(self, name='Usine'):
        return self.client.post('/api/v1/directory/sites/', {'name': name, 'city': 'Abidjan', 'activity': 'Agro-industrie'}, format='json').data

    def make_mission(self, **extra):
        body = {'object': 'Visite de risques 2027', 'mandant': str(self.client_org.pk), 'insured': str(self.group.pk),
                'start_date': '2027-01-15', 'end_date': '2027-03-31', 'manager': self.rev.pk, **extra}
        return self.client.post('/api/v1/missions/', body, format='json')


class DirectoryTests(Base):
    def test_sites_get_permanent_codes_and_homonyms_stay_distinct(self):
        self.as_user(self.rev)
        a, b = self.make_site('Usine Nord'), self.make_site('Usine Nord')
        self.assertNotEqual(a['id'], b['id'])
        self.assertNotEqual(a['permanent_code'], b['permanent_code'])
        self.assertTrue(a['permanent_code'].startswith('SITE-'))

    def test_engineer_cannot_browse_directory(self):
        self.as_user(self.e1)
        self.assertEqual(self.client.get('/api/v1/directory/sites/').status_code, 403)
        self.assertEqual(self.client.get('/api/v1/directory/organizations/').status_code, 403)

    def test_company_operates_several_sites(self):
        self.as_user(self.rev)
        for n in ('A', 'B'):
            self.client.post('/api/v1/directory/sites/', {'name': n, 'operating_company': str(self.group.pk)}, format='json')
        self.assertEqual(self.client.get(f'/api/v1/directory/sites/?operating_company={self.group.pk}').data['count'], 2)


class MissionTests(Base):
    def test_r01_single_site_client_without_group(self):
        self.as_user(self.rev)
        r = self.make_mission(organizations=[{'organization': str(self.client_org.pk), 'role': 'MANDANT'},
                                             {'organization': str(self.group.pk), 'role': 'INSURED_GROUP'}])
        self.assertEqual(r.status_code, 201, r.data)
        self.assertRegex(r.data['reference'], r'^MIS-2027-\d{3}$')
        self.assertFalse(r.data['is_multi_site'])
        self.assertEqual({o['role'] for o in r.data['organizations']}, {'MANDANT', 'INSURED_GROUP'})
        site = self.make_site()
        ms = self.client.post(f"/api/v1/missions/{r.data['id']}/sites/", {'site_id': site['id'], 'engineer': self.e1.pk}, format='json')
        self.assertEqual(ms.status_code, 201, ms.data)
        self.assertEqual(ms.data['status'], 'PREPARATION')
        dup = self.client.post(f"/api/v1/missions/{r.data['id']}/sites/", {'site_id': site['id']}, format='json')
        self.assertEqual(dup.status_code, 409)

    def test_default_priority_scale_is_standard(self):
        scale = PriorityScale.objects.get(is_default=True)
        self.assertEqual({l.priority: l.target_days for l in scale.levels.all()}, {'P1': 0, 'P2': 30, 'P3': 90, 'P4': 180})

    def test_organization_roles_are_per_mission(self):
        self.as_user(self.rev)
        m1 = self.make_mission(organizations=[{'organization': str(self.client_org.pk), 'role': 'INSURER'}]).data
        m2 = self.make_mission(organizations=[{'organization': str(self.client_org.pk), 'role': 'BROKER'}]).data
        self.assertEqual(m1['organizations'][0]['role'], 'INSURER')
        self.assertEqual(m2['organizations'][0]['role'], 'BROKER')

    def test_reviewer_forced_as_manager_and_sees_only_own_missions(self):
        self.as_user(self.rev)
        self.make_mission(manager=self.rev2.pk)
        self.assertEqual(Mission.objects.get().manager, self.rev)
        self.as_user(self.rev2)
        self.assertEqual(self.client.get('/api/v1/missions/').data['count'], 0)
        mid = Mission.objects.get().pk
        self.assertEqual(self.client.get(f'/api/v1/missions/{mid}/').status_code, 403)
        self.assertEqual(self.client.patch(f'/api/v1/missions/{mid}/', {'object': 'x'}, format='json').status_code, 403)

    def test_date_validation(self):
        self.as_user(self.rev)
        self.assertEqual(self.make_mission(end_date='2026-01-01').status_code, 400)

    def test_duplicate_mission_keeps_structure_without_data(self):
        self.as_user(self.rev)
        m = self.make_mission(organizations=[{'organization': str(self.client_org.pk), 'role': 'MANDANT'}]).data
        site = self.make_site()
        self.client.post(f"/api/v1/missions/{m['id']}/sites/", {'site_id': site['id'], 'engineer': self.e1.pk}, format='json')
        r = self.client.post(f"/api/v1/missions/{m['id']}/duplicate/", {'start_date': '2028-01-10', 'end_date': '2028-03-01'}, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(str(r.data['parent_mission']), m['id'])
        new = MissionSite.objects.get(mission_id=r.data['id'])
        self.assertEqual((new.engineer, new.status), (self.e1, 'PREPARATION'))
        self.assertIsNotNone(new.carried_over_from)

    def test_dependency_requires_sites_in_mission(self):
        self.as_user(self.rev)
        m = self.make_mission().data
        a, b, c = self.make_site('A'), self.make_site('B'), self.make_site('C')
        for s in (a, b):
            self.client.post(f"/api/v1/missions/{m['id']}/sites/", {'site_id': s['id']}, format='json')
        ok = self.client.post(f"/api/v1/missions/{m['id']}/dependencies/", {'from_site': a['id'], 'to_site': b['id'], 'kind': 'Approvisionnement'}, format='json')
        self.assertEqual(ok.status_code, 201, ok.data)
        bad = self.client.post(f"/api/v1/missions/{m['id']}/dependencies/", {'from_site': a['id'], 'to_site': c['id']}, format='json')
        self.assertEqual(bad.status_code, 400)
        same = self.client.post(f"/api/v1/missions/{m['id']}/dependencies/", {'from_site': a['id'], 'to_site': a['id']}, format='json')
        self.assertEqual(same.status_code, 400)

    def test_same_site_returns_in_later_mission(self):
        self.as_user(self.rev)
        site = self.make_site()
        for _ in range(2):
            m = self.make_mission().data
            self.assertEqual(self.client.post(f"/api/v1/missions/{m['id']}/sites/", {'site_id': site['id']}, format='json').status_code, 201)
        self.assertEqual(MissionSite.objects.filter(site_id=site['id']).count(), 2)


class CampaignScopeTests(Base):
    """R02 — campagne de cinq sites, deux ingénieurs, refus hors affectation."""

    def setUp(self):
        super().setUp()
        self.as_user(self.rev)
        self.mission = self.make_mission().data
        self.ms = []
        for i in range(5):
            site = self.make_site(f'Site {i + 1}')
            eng = self.e1 if i < 3 else self.e2
            r = self.client.post(f"/api/v1/missions/{self.mission['id']}/sites/", {'site_id': site['id'], 'engineer': eng.pk}, format='json')
            self.ms.append(r.data)

    def test_multi_site_flag_and_counts(self):
        m = self.client.get(f"/api/v1/missions/{self.mission['id']}/").data
        self.assertTrue(m['is_multi_site'])
        self.assertEqual(m['site_count'], 5)

    def test_engineer_sees_only_own_sites(self):
        self.as_user(self.e1)
        self.assertEqual(self.client.get('/api/v1/mission-sites/').data['count'], 3)
        self.assertEqual(len(self.client.get(f"/api/v1/missions/{self.mission['id']}/sites/").data), 3)
        self.as_user(self.e2)
        self.assertEqual(self.client.get('/api/v1/mission-sites/').data['count'], 2)

    def test_direct_url_outside_assignment_is_refused(self):
        other_site = self.ms[4]['id']  # affecté à e2
        self.as_user(self.e1)
        self.assertEqual(self.client.get(f'/api/v1/mission-sites/{other_site}/').status_code, 403)
        self.assertEqual(self.client.get(f'/api/v1/mission-sites/{other_site}/visits/').status_code, 403)
        self.assertEqual(self.client.post(f'/api/v1/mission-sites/{other_site}/transition/', {'target': 'IN_PROGRESS'}, format='json').status_code, 403)
        self.assertEqual(self.client.get(f"/api/v1/mission-sites/{self.ms[0]['id']}/").status_code, 200)

    def test_engineer_cannot_manage_mission_or_assign(self):
        self.as_user(self.e1)
        mid = self.mission['id']
        self.assertEqual(self.client.post('/api/v1/missions/', {}, format='json').status_code, 403)
        self.assertEqual(self.client.patch(f'/api/v1/missions/{mid}/', {'object': 'x'}, format='json').status_code, 403)
        self.assertEqual(self.client.patch(f"/api/v1/mission-sites/{self.ms[0]['id']}/", {'engineer': self.e2.pk}, format='json').status_code, 403)

    def test_engineer_without_assignment_has_no_mission_access(self):
        e3 = mk('e3@r.test', Role.ENGINEER)
        self.as_user(e3)
        self.assertEqual(self.client.get('/api/v1/missions/').data['count'], 0)
        self.assertEqual(self.client.get(f"/api/v1/missions/{self.mission['id']}/").status_code, 403)

    def test_reassign_only_to_active_engineers_and_audited(self):
        url = f"/api/v1/mission-sites/{self.ms[0]['id']}/"
        self.assertEqual(self.client.patch(url, {'engineer': self.rev.pk}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(url, {'engineer': self.e2.pk}, format='json').status_code, 200)
        self.assertTrue(AuditLog.objects.filter(action='ASSIGN', after={'engineer': 'e2@r.test'}).exists())
        self.as_user(self.e1)
        self.assertEqual(self.client.get(url).status_code, 403)  # n'est plus affecté

    def test_admin_sees_all(self):
        self.as_user(self.admin)
        self.assertEqual(self.client.get('/api/v1/mission-sites/').data['count'], 5)


class WorkflowTests(Base):
    def setUp(self):
        super().setUp()
        self.as_user(self.rev)
        m = self.make_mission().data
        site = self.make_site()
        self.ms = self.client.post(f"/api/v1/missions/{m['id']}/sites/", {'site_id': site['id'], 'engineer': self.e1.pk}, format='json').data['id']
        self.url = f'/api/v1/mission-sites/{self.ms}/transition/'

    def go(self, user, target):
        self.as_user(user)
        return self.client.post(self.url, {'target': target}, format='json')

    def test_full_cycle_with_roles(self):
        self.assertEqual(self.go(self.e1, 'IN_PROGRESS').data['status'], 'IN_PROGRESS')
        self.assertEqual(self.go(self.e1, 'VALIDATED').status_code, 422)  # saut interdit
        self.assertEqual(self.go(self.e1, 'SUBMITTED').data['status'], 'SUBMITTED')
        self.assertEqual(self.go(self.e1, 'VALIDATED').status_code, 403)  # un ingénieur ne valide pas
        self.assertEqual(self.go(self.rev, 'TO_COMPLETE').data['status'], 'TO_COMPLETE')
        self.assertEqual(self.go(self.e1, 'SUBMITTED').data['status'], 'SUBMITTED')
        self.assertEqual(self.go(self.rev2, 'VALIDATED').status_code, 403)  # autre responsable : hors périmètre
        self.assertEqual(self.go(self.rev, 'VALIDATED').data['status'], 'VALIDATED')
        self.assertEqual(self.go(self.admin, 'PUBLISHED').status_code, 403)
        self.assertEqual(self.go(self.rev, 'PUBLISHED').data['code'], 'publish_via_report')   # la publication passe par le rapport (étape 7)
        actions = set(AuditLog.objects.values_list('action', flat=True))
        self.assertTrue({'TRANSITION', 'VALIDATE'} <= actions)

    def test_publish_requires_signing_right(self):
        self.go(self.e1, 'IN_PROGRESS'); self.go(self.e1, 'SUBMITTED'); self.go(self.rev, 'VALIDATED')
        self.rev.can_sign_technical_opinion = False
        self.rev.save()
        self.assertEqual(self.go(self.rev, 'PUBLISHED').status_code, 403)

    def test_cannot_start_without_engineer(self):
        self.as_user(self.rev)
        self.client.patch(f'/api/v1/mission-sites/{self.ms}/', {'engineer': None}, format='json')
        self.assertEqual(self.go(self.rev, 'IN_PROGRESS').data['code'], 'no_engineer')

    def test_visits_and_locking(self):
        self.go(self.e1, 'IN_PROGRESS')
        self.as_user(self.e1)
        url = f'/api/v1/mission-sites/{self.ms}/visits/'
        r = self.client.post(url, {'visited_on': '2027-01-20', 'restrictions': 'Zone chaudière inaccessible',
                                   'participants': [{'name': 'M. Diallo', 'function': 'Directeur'}]}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        self.assertFalse(r.data['is_follow_up'])
        r2 = self.client.post(url, {'visited_on': '2027-02-02'}, format='json')
        self.assertTrue(r2.data['is_follow_up'])
        self.assertEqual(len(self.client.get(url).data), 2)
        self.go(self.e1, 'SUBMITTED'); self.go(self.rev, 'VALIDATED')
        self.as_user(self.e1)
        self.assertEqual(self.client.post(url, {'visited_on': '2027-03-01'}, format='json').status_code, 422)

    def test_remove_site_only_in_preparation(self):
        self.as_user(self.rev)
        self.go(self.e1, 'IN_PROGRESS')
        self.as_user(self.rev)
        self.assertEqual(self.client.delete(f'/api/v1/mission-sites/{self.ms}/').status_code, 422)


class PriorityScaleEditingTests(Base):
    def test_admin_edits_the_scale_and_new_actions_follow_it(self):
        self.as_user(self.admin)
        scale = PriorityScale.objects.get(is_default=True)
        r = self.client.patch(f'/api/v1/priority-scales/{scale.pk}/', {'levels': [{'priority': 'P2', 'label': 'P2 · orange', 'color': '#f08c00', 'target_days': 15, 'requires_same_day_alert': False}]}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual({l['priority']: l['target_days'] for l in r.data['levels']}, {'P1': 0, 'P2': 15, 'P3': 90, 'P4': 180})
        self.as_user(self.rev)
        self.assertEqual(self.client.patch(f'/api/v1/priority-scales/{scale.pk}/', {'name': 'x'}, format='json').status_code, 403)

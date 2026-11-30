from django.core.management.base import BaseCommand

from apps.accounts.models import User
from apps.common.roles import Role

DEMO = [
    ('admin@riseing.test', 'Admin', 'Cabinet', Role.ADMIN, False),
    ('relecteur@riseing.test', 'Awa', 'Relectrice', Role.REVIEWER, True),
    ('ingenieur1@riseing.test', 'Koffi', 'Ingénieur', Role.ENGINEER, False),
    ('ingenieur2@riseing.test', 'Mariam', 'Ingénieure', Role.ENGINEER, False),
]


class Command(BaseCommand):
    help = 'Crée des comptes de démonstration (mot de passe : Password_Demo_1).'

    def handle(self, *args, **opts):
        for email, first, last, role, sign in DEMO:
            user, created = User.objects.get_or_create(email=email, defaults=dict(
                first_name=first, last_name=last, role=role, can_sign_technical_opinion=sign))
            if created:
                user.set_password('Password_Demo_1')
                user.save()
            self.stdout.write(f"{'créé ' if created else 'existe'} {email}")
        self.seed_catalogue()
        self.seed_campaign()

    def seed_campaign(self):
        """Campagne multi-sites fictive (5 établissements génériques : le classeur pilote n'est pas encore importé)."""
        from datetime import date

        from apps.directory.application.use_cases import CreateSiteUseCase
        from apps.directory.infrastructure.models import Organization, Site
        from apps.missions.application.use_cases import AddSiteToMissionUseCase, CreateMissionUseCase
        from apps.missions.infrastructure.models import Mission

        if Mission.objects.filter(object__startswith='[DÉMO]').exists():
            return
        gna, _ = Organization.objects.get_or_create(name='GNA Assurances')
        yeshi, _ = Organization.objects.get_or_create(name='Groupe YESHI')
        rev, e1, e2 = (User.objects.get(email=f'{n}@riseing.test') for n in ('relecteur', 'ingenieur1', 'ingenieur2'))
        mission = CreateMissionUseCase().execute(
            object='[DÉMO] Campagne de visites de risques 2027', mandant=gna, insured=yeshi, start_date=date(2027, 1, 15),
            end_date=date(2027, 3, 31), manager=rev,
            organizations=[{'organization': gna, 'role': 'INSURER'}, {'organization': yeshi, 'role': 'INSURED_GROUP'}])
        for i in range(1, 6):
            site = CreateSiteUseCase().execute(name=f'Établissement pilote {i}', city='Abidjan', operating_company=yeshi, activity='À préciser')
            AddSiteToMissionUseCase().execute(mission, site=site, engineer=e1 if i <= 3 else e2)
        self.stdout.write(f'campagne {mission.reference} créée (5 sites, 2 ingénieurs)')

    def seed_catalogue(self):
        """Mini-catalogue FICTIF pour tester les dossiers (le vrai catalogue viendra de l'import du classeur)."""
        from apps.questionnaires.application.use_cases import PublishVersionUseCase
        from apps.questionnaires.infrastructure.models import ActivityModule, Question, QuestionnaireVersion, Theme

        if QuestionnaireVersion.objects.filter(name__startswith='[DÉMO]').exists():
            return
        t = {c: Theme.objects.get_or_create(code=c, defaults={'label': l, 'order': o})[0]
             for o, (c, l) in enumerate([('INC', 'Incendie'), ('ELE', 'Électricité'), ('PRO', 'Protection'), ('ORG', 'Organisation')], 1)}
        froid, _ = ActivityModule.objects.get_or_create(code='FROID', defaults={'label': 'Chaîne du froid'})
        v = QuestionnaireVersion.objects.create(name='[DÉMO] Catalogue', version_no=(QuestionnaireVersion.objects.count() + 1), notes='Données fictives')
        rows = [('INC-01', 'INC', None, 'Un système de détection incendie est-il installé et opérationnel ?', ['DIRECT_OBSERVATION', 'DOCUMENTED_TEST']),
                ('INC-02', 'INC', None, 'Les extincteurs sont-ils contrôlés annuellement ?', ['MAINTENANCE_DECLARATION', 'DIRECT_OBSERVATION']),
                ('ELE-01', 'ELE', None, 'Un contrôle thermographique des tableaux électriques a-t-il été réalisé ?', ['DOCUMENTED_TEST']),
                ('PRO-01', 'PRO', None, 'La réserve d’eau incendie est-elle dimensionnée ?', ['DIRECT_OBSERVATION', 'DOCUMENTED_TEST']),
                ('ORG-01', 'ORG', None, 'Un plan de continuité d’activité existe-t-il ?', ['MAINTENANCE_DECLARATION']),
                ('FRO-01', 'ORG', froid, 'Les températures des chambres froides sont-elles enregistrées ?', ['DOCUMENTED_TEST'])]
        for i, (code, th, mod, label, modes) in enumerate(rows, 1):
            Question.objects.create(version=v, code=code, theme=t[th], module=mod, label=label, allowed_modes=modes, order=i)
        PublishVersionUseCase().execute(v)
        from apps.missions.infrastructure.models import MissionSite
        MissionSite.objects.filter(questionnaire_version__isnull=True).update(questionnaire_version=v)
        self.stdout.write(f'catalogue démo v{v.version_no} publié')

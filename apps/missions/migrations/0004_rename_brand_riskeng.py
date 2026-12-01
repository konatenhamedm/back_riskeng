"""Changement de marque : RISE’ING → RISKENG dans le barème par défaut déjà créé."""
from django.db import migrations


def rename(apps, schema_editor):
    apps.get_model('missions', 'PriorityScale').objects.filter(name='Barème standard RISE’ING').update(name='Barème standard RISKENG')


class Migration(migrations.Migration):
    dependencies = [('missions', '0003_missionsite_activity_modules_and_more')]
    operations = [migrations.RunPython(rename, migrations.RunPython.noop)]

"""Changement de marque : RISE’ING → RISKENG dans les modèles de rapport et cachets déjà enregistrés."""
from django.db import migrations

OLD, NEW = 'RISE’ING', 'RISKENG'


def rename(apps, schema_editor):
    for model, fields in (('ReportTemplate', ('name', 'footer_text', 'cover_title')), ('Stamp', ('label',))):
        M = apps.get_model('reporting', model)
        for obj in M.objects.all():
            changed = False
            for f in fields:
                v = getattr(obj, f, None)
                if isinstance(v, str) and OLD in v:
                    setattr(obj, f, v.replace(OLD, NEW)); changed = True
            if changed:
                obj.save()


class Migration(migrations.Migration):
    dependencies = [('reporting', '0001_initial')]
    operations = [migrations.RunPython(rename, migrations.RunPython.noop)]

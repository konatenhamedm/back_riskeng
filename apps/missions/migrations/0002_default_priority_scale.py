from django.db import migrations

LEVELS = [('P1', 'P1 · rouge', '#d92d20', 0, True), ('P2', 'P2 · orange', '#f08c00', 30, False),
          ('P3', 'P3 · jaune', '#e5b800', 90, False), ('P4', 'P4 · bleu', '#2e7bd6', 180, False)]


def create_default(apps, schema_editor):
    Scale, Level = apps.get_model('missions', 'PriorityScale'), apps.get_model('missions', 'PriorityScaleLevel')
    scale, created = Scale.objects.get_or_create(name='Barème standard RISE’ING', defaults={'is_default': True})
    if created:
        Level.objects.bulk_create([Level(scale=scale, priority=p, label=l, color=c, target_days=d, requires_same_day_alert=a) for p, l, c, d, a in LEVELS])


class Migration(migrations.Migration):
    dependencies = [('missions', '0001_initial')]
    operations = [migrations.RunPython(create_default, migrations.RunPython.noop)]

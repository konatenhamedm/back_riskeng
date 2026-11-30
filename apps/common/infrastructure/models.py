from django.conf import settings
from django.db import models, transaction


class Counter(models.Model):
    """Compteurs atomiques (codes permanents des sites, références de mission)."""

    name = models.CharField(max_length=60, primary_key=True)
    value = models.PositiveBigIntegerField(default=0)


def next_value(name: str) -> int:
    with transaction.atomic():
        counter, _ = Counter.objects.select_for_update().get_or_create(name=name)
        counter.value += 1
        counter.save(update_fields=['value'])
        return counter.value


class ClientMutation(models.Model):
    """Rejeu sans doublon : une mutation envoyée deux fois (coupure réseau) renvoie la réponse déjà calculée."""

    client_uuid = models.UUIDField()
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    method = models.CharField(max_length=8)
    path = models.CharField(max_length=300)
    status = models.PositiveSmallIntegerField()
    body = models.JSONField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'client_uuid'], name='uniq_client_mutation')]

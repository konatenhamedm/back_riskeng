from django.conf import settings
from django.db import models

from apps.common.infrastructure.base import UUIDModel


class Formula(UUIDModel):
    """Emplacement de calcul (fourni d'origine ou libre). Le contenu vit dans les versions, immuables."""

    code = models.CharField(max_length=60, unique=True)
    label = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=12, default='CUSTOM')
    unit = models.CharField(max_length=20, blank=True)       # unité du résultat (FCFA, %, min…)
    decimals = models.PositiveSmallIntegerField(default=0)   # arrondi à l'AFFICHAGE uniquement
    is_builtin = models.BooleanField(default=False)          # utilisée par l'application : non supprimable, variables figées

    class Meta:
        ordering = ['category', 'code']

    def __str__(self):
        return self.code


class FormulaVersion(UUIDModel):
    """Version immuable d'une formule : on ne modifie jamais, on ajoute. Les valeurs validées gardent le numéro de version utilisé."""

    formula = models.ForeignKey(Formula, on_delete=models.CASCADE, related_name='versions')
    version_no = models.PositiveIntegerField()
    expression = models.TextField()
    variables = models.JSONField(default=list)    # [{name, label, unit, kind, required}]
    validations = models.JSONField(default=list)  # [{expr, message}] : conditions bloquantes
    test_cases = models.JSONField(default=list)   # [{name, inputs, expected | expected_status}]
    comment = models.CharField(max_length=300, blank=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['-version_no']
        constraints = [models.UniqueConstraint(fields=['formula', 'version_no'], name='uniq_formula_version')]


class Parameter(UUIDModel):
    """Constante nommée réutilisable dans toutes les formules (ex. p_tva = 18)."""

    code = models.CharField(max_length=40, unique=True)   # p_xxx
    label = models.CharField(max_length=150)
    value = models.DecimalField(max_digits=24, decimal_places=8)
    unit = models.CharField(max_length=20, blank=True)
    description = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ['code']

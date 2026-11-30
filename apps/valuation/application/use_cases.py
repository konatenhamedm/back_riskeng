from django.db import transaction
from django.utils import timezone

from apps.accounts.application import audit
from apps.common.exceptions import DomainError
from apps.formulas.application.service import Registry
from apps.missions.application.access import assert_can_contribute, assert_site_manager
from apps.valuation.application import calc as vcalc
from apps.valuation.infrastructure.models import CapitalReconciliation, Category

FORMULAS_BY_CATEGORY = {Category.BUILDING: ['BUILDING_VALUE'], Category.EQUIPMENT: ['EQUIPMENT_VALUE'], Category.STOCK_OWN: ['STOCK_VALUE'], Category.STOCK_THIRD: ['STOCK_VALUE']}


def invalidate_validation(ms, *categories):
    """Toute modification de l'inventaire retire la validation : un poste modifié ne reste pas un capital validé sans nouvelle revue."""
    CapitalReconciliation.objects.filter(mission_site=ms, category__in=categories).update(
        validated_value=None, validated_by=None, validated_at=None, validated_formulas={}, is_reviewed=False)


class SaveLineUseCase:
    @transaction.atomic
    def execute(self, *, ms, actor, model, instance=None, **fields):
        assert_can_contribute(actor, ms)
        old_cat = vcalc.category_of(instance) if instance else None
        obj = instance or model(mission_site=ms)
        for k, v in fields.items():
            setattr(obj, k, v)
        obj.save()
        invalidate_validation(ms, *{c for c in (old_cat, vcalc.category_of(obj)) if c})
        return obj


class DeleteLineUseCase:
    @transaction.atomic
    def execute(self, *, obj, actor):
        assert_can_contribute(actor, obj.mission_site)
        cat = vcalc.category_of(obj)
        ms = obj.mission_site
        obj.delete()
        invalidate_validation(ms, cat)


class SaveReconciliationUseCase:
    @transaction.atomic
    def execute(self, *, ms, category, actor, **fields) -> CapitalReconciliation:
        assert_can_contribute(actor, ms)
        if category not in Category.values:
            raise DomainError('Catégorie inconnue.', 'invalid_category', status_code=400)
        rec, _ = CapitalReconciliation.objects.get_or_create(mission_site=ms, category=category)
        if 'is_reviewed' in fields:
            assert_site_manager(actor, ms)  # la revue appartient au relecteur
        for k, v in fields.items():
            setattr(rec, k, v)
        if any(k in fields for k in ('declared', 'bases_comparable')) and rec.validated_value is not None:
            rec.validated_value, rec.validated_by, rec.validated_at, rec.validated_formulas = None, None, None, {}
        rec.save()
        return rec


class ValidateCapitalUseCase:
    """Valeur validée = évaluation complète, chiffrée et revue. Un poste incomplet ne peut pas devenir un capital validé."""

    @transaction.atomic
    def execute(self, *, ms, category, actor, request=None) -> CapitalReconciliation:
        assert_site_manager(actor, ms)
        reg = Registry.load()
        cat = next((c for c in vcalc.reconcile(reg, ms)['categories'] if c['category'] == category), None)
        if cat is None:
            raise DomainError('Catégorie inconnue.', 'invalid_category', status_code=400)
        if not cat['can_validate']:
            raise DomainError('Validation impossible : ' + ' '.join(cat['blockers']), 'capital_not_validatable', status_code=422, extra={'blockers': cat['blockers']})
        rec = CapitalReconciliation.objects.get(mission_site=ms, category=category)
        rec.validated_value, rec.validated_by, rec.validated_at = cat['evaluated'], actor, timezone.now()
        rec.validated_formulas = {code: reg.versions[code].version_no for code in FORMULAS_BY_CATEGORY[category]}   # traçabilité des formules utilisées
        rec.save()
        audit.record(audit.Action.VALIDATE, actor=actor, request=request, obj=rec, after={'category': category, 'value': str(cat['evaluated']), 'formulas': rec.validated_formulas})
        return rec

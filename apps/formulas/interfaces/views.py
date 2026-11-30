from decimal import Decimal

from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.exceptions import DomainError
from apps.common.permissions import RoleBasedPermission
from apps.common.roles import ADMIN_ROLES, REVIEW_ROLES
from apps.formulas.application import service as svc
from apps.formulas.domain import engine
from apps.formulas.domain.catalog import CATEGORY_LABEL
from apps.formulas.infrastructure.models import Formula, Parameter

from . import serializers as s


@extend_schema(tags=['Formules'])
class FormulaViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """Formules modifiables depuis l'interface : lecture admin/relecteur, écriture réservée à l'administrateur du cabinet."""

    serializer_class = s.FormulaSerializer
    permission_classes = [RoleBasedPermission]
    read_roles = REVIEW_ROLES
    write_roles = ADMIN_ROLES
    lookup_field = 'code'
    pagination_class = None

    def get_queryset(self):
        svc.ensure_builtin()
        return Formula.objects.prefetch_related('versions')

    @extend_schema(request=s.CreateFormulaSerializer, responses=s.FormulaSerializer)
    def create(self, request):
        data = s.CreateFormulaSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        f = svc.CreateCustomFormulaUseCase().execute(
            code=v['code'], label=v['label'], description=v.get('description', ''), unit=v.get('unit', ''), decimals=v.get('decimals', 2),
            expression=v['expression'], variables=v.get('variables', []), validations=v.get('validations', []), test_cases=v.get('test_cases', []),
            actor=request.user, request=request)
        return Response(s.FormulaSerializer(self.get_queryset().get(pk=f.pk)).data, status=status.HTTP_201_CREATED)

    def destroy(self, request, code=None):
        f = self.get_object()
        if f.is_builtin:
            raise DomainError("Une formule d'origine ne peut pas être supprimée (utilisez « Restaurer »).", 'builtin_formula', status_code=409)
        f.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=s.SaveVersionSerializer, responses=s.FormulaSerializer)
    @action(detail=True, methods=['post'])
    def versions(self, request, code=None):
        """Nouvelle version (l'historique est conservé). Refusée si la syntaxe est invalide ou si un cas d'essai échoue."""
        f = self.get_object()
        data = s.SaveVersionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        svc.SaveVersionUseCase().execute(f, expression=v['expression'], variables=v.get('variables'), validations=v.get('validations', []),
                                         test_cases=v.get('test_cases', []), comment=v.get('comment', ''), actor=request.user, request=request)
        changed = []
        for k in ('label', 'description'):
            if k in v:
                setattr(f, k, v[k]); changed.append(k)
        if changed:
            f.save(update_fields=[*changed, 'updated_at'])
        return Response(s.FormulaSerializer(self.get_queryset().get(pk=f.pk)).data)

    @extend_schema(responses=s.FormulaVersionSerializer(many=True))
    @action(detail=True, methods=['get'])
    def history(self, request, code=None):
        return Response(s.FormulaVersionSerializer(self.get_object().versions.all(), many=True).data)

    @extend_schema(request=None, responses=s.FormulaSerializer)
    @action(detail=True, methods=['post'])
    def reset(self, request, code=None):
        f = self.get_object()
        svc.ResetBuiltinUseCase().execute(f, actor=request.user, request=request)
        return Response(s.FormulaSerializer(self.get_queryset().get(pk=f.pk)).data)

    @extend_schema(request=None)
    @action(detail=True, methods=['post'], url_path='run-tests')
    def run_tests(self, request, code=None):
        """Rejoue les cas d'essai de la version courante."""
        f = self.get_object()
        v = f.versions.first()
        params = {p.code: p.value for p in Parameter.objects.all()}
        names = [x['name'] for x in v.variables]
        res = engine.run_cases(v.expression, svc.with_params(v.test_cases, params), validations=v.validations, required=[x['name'] for x in v.variables if x.get('required', True)], allowed=[*names, *params])
        return Response({'ok': all(r['ok'] for r in res), 'results': res})


@extend_schema(tags=['Formules'], request=s.EvaluateSerializer)
class EvaluateView(APIView):
    """Banc d'essai pour l'éditeur : évalue une expression avec des valeurs libres ; n'écrit rien."""

    permission_classes = [RoleBasedPermission]
    read_roles = REVIEW_ROLES
    write_roles = REVIEW_ROLES
    throttle_scope = 'sensitive'

    def post(self, request):
        data = s.EvaluateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        params = {p.code: p.value for p in Parameter.objects.all()}
        values = {k: (None if x in (None, '') else x) for k, x in (v.get('values') or {}).items()}
        try:
            names = engine.variables_of(v['expression'], *[r['expr'] for r in v.get('validations', [])])
            r = engine.evaluate(v['expression'], {**params, **values, **{n: values.get(n) for n in names if n not in params}}, validations=v.get('validations', []),
                                required=v.get('required'))
            return Response({**r.as_dict(), 'variables': sorted(names - set(params)), 'parameters_used': sorted(names & set(params))})
        except engine.FormulaError as e:
            return Response({'status': 'SYNTAX', 'value': None, 'missing': [], 'message': e.message, 'kind': e.kind, 'variables': [], 'parameters_used': []})


@extend_schema(tags=['Formules'])
class ParameterViewSet(viewsets.ModelViewSet):
    queryset = Parameter.objects.all()
    serializer_class = s.ParameterSerializer
    permission_classes = [RoleBasedPermission]
    read_roles = REVIEW_ROLES
    write_roles = ADMIN_ROLES
    pagination_class = None

    def perform_destroy(self, instance):
        used = [v.formula.code for v in svc.Registry.load().versions.values() if instance.code in svc.engine.variables_of(v.expression, *[x['expr'] for x in v.validations])]
        if used:
            raise DomainError(f"Ce paramètre est utilisé par : {', '.join(sorted(used))}.", 'parameter_in_use', status_code=409)
        instance.delete()


@extend_schema(tags=['Formules'])
class MetaView(APIView):
    """Aide à l'éditeur : fonctions disponibles, catégories."""

    permission_classes = [RoleBasedPermission]
    read_roles = REVIEW_ROLES
    write_roles = REVIEW_ROLES

    def get(self, request):
        return Response({'functions': [{'signature': a, 'help': b} for a, b in engine.FUNCTIONS_HELP], 'categories': CATEGORY_LABEL,
                         'syntax': ['Opérateurs : + − × ÷ et puissance entière (2 ** 3)', 'Comparaisons : < <= > >= = ≠', 'Décimales : 0,18 (avec « ; » entre arguments) ou 0.18',
                                    'Une entrée manquante donne « À compléter » ; zéro est une valeur.']})

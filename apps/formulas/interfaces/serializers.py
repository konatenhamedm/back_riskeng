import re

from rest_framework import serializers

from apps.formulas.domain.catalog import CATEGORY_LABEL
from apps.formulas.infrastructure.models import Formula, FormulaVersion, Parameter


class VariableSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=60)
    label = serializers.CharField(max_length=150, required=False, allow_blank=True)
    unit = serializers.CharField(max_length=30, required=False, allow_blank=True)
    kind = serializers.ChoiceField(choices=['number', 'percent', 'flag'], required=False, default='number')
    required = serializers.BooleanField(required=False, default=True)


class ValidationRuleSerializer(serializers.Serializer):
    expr = serializers.CharField(max_length=300)
    message = serializers.CharField(max_length=300, required=False, allow_blank=True)


class TestCaseSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    inputs = serializers.DictField(child=serializers.JSONField(allow_null=True), required=False)
    expected = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    expected_status = serializers.ChoiceField(choices=['OK', 'INCOMPLETE', 'BLOCKED', 'ERROR'], required=False, allow_null=True, allow_blank=True)


class FormulaVersionSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source='author.full_name', read_only=True, default=None)

    class Meta:
        model = FormulaVersion
        fields = ['id', 'version_no', 'expression', 'variables', 'validations', 'test_cases', 'comment', 'author_name', 'created_at']


class FormulaSerializer(serializers.ModelSerializer):
    """Formule avec sa version courante."""

    category_label = serializers.SerializerMethodField()
    current = serializers.SerializerMethodField()
    version_count = serializers.SerializerMethodField()

    class Meta:
        model = Formula
        fields = ['id', 'code', 'label', 'description', 'category', 'category_label', 'unit', 'decimals', 'is_builtin', 'current', 'version_count']

    def get_category_label(self, o) -> str:
        return CATEGORY_LABEL.get(o.category, o.category)

    def get_current(self, o):
        v = max(o.versions.all(), key=lambda x: x.version_no, default=None)
        return FormulaVersionSerializer(v).data if v else None

    def get_version_count(self, o) -> int:
        return len(o.versions.all())


class SaveVersionSerializer(serializers.Serializer):
    expression = serializers.CharField(max_length=600)
    variables = VariableSerializer(many=True, required=False)
    validations = ValidationRuleSerializer(many=True, required=False)
    test_cases = TestCaseSerializer(many=True, required=False)
    comment = serializers.CharField(max_length=300, required=False, allow_blank=True)
    label = serializers.CharField(max_length=200, required=False)
    description = serializers.CharField(required=False, allow_blank=True)


class CreateFormulaSerializer(SaveVersionSerializer):
    code = serializers.CharField(max_length=60)
    label = serializers.CharField(max_length=200)
    unit = serializers.CharField(max_length=20, required=False, allow_blank=True)
    decimals = serializers.IntegerField(min_value=0, max_value=8, required=False, default=2)


class EvaluateSerializer(serializers.Serializer):
    """Banc d'essai : n'importe quelle expression avec des valeurs libres (aucune écriture)."""

    expression = serializers.CharField(max_length=600)
    values = serializers.DictField(child=serializers.JSONField(allow_null=True), required=False)
    validations = ValidationRuleSerializer(many=True, required=False)
    required = serializers.ListField(child=serializers.CharField(), required=False)


class ParameterSerializer(serializers.ModelSerializer):
    class Meta:
        model = Parameter
        fields = ['id', 'code', 'label', 'value', 'unit', 'description']
        read_only_fields = ['id']

    def validate_code(self, v):
        if not re.match(r'^p_[a-z0-9_]{1,37}$', v):
            raise serializers.ValidationError('Le code commence par « p_ » : minuscules, chiffres et _ (ex. p_tva).')
        return v

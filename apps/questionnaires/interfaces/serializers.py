from rest_framework import serializers

from apps.questionnaires.infrastructure.models import ActivityModule, Question, QuestionnaireVersion, Theme, VerificationMode


class ThemeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Theme
        fields = ['id', 'code', 'label', 'order']


class ActivityModuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = ActivityModule
        fields = ['id', 'code', 'label']


class VersionSerializer(serializers.ModelSerializer):
    question_count = serializers.IntegerField(read_only=True, default=0)
    copy_from = serializers.PrimaryKeyRelatedField(queryset=QuestionnaireVersion.objects.all(), write_only=True, required=False, allow_null=True)

    class Meta:
        model = QuestionnaireVersion
        fields = ['id', 'name', 'version_no', 'status', 'published_at', 'notes', 'question_count', 'copy_from']
        read_only_fields = ['id', 'version_no', 'status', 'published_at']


class QuestionSerializer(serializers.ModelSerializer):
    theme_label = serializers.CharField(source='theme.label', read_only=True)
    module_label = serializers.CharField(source='module.label', read_only=True, default=None)

    class Meta:
        model = Question
        fields = ['id', 'version', 'code', 'theme', 'theme_label', 'module', 'module_label', 'label', 'guidance', 'expected_checks',
                  'allowed_modes', 'order', 'is_required']
        read_only_fields = ['id']

    def validate_allowed_modes(self, value):
        bad = [m for m in value if m not in VerificationMode.values]
        if bad:
            raise serializers.ValidationError(f'Modes inconnus : {", ".join(bad)}')
        return value

    def validate(self, attrs):
        version = attrs.get('version') or getattr(self.instance, 'version', None)
        code = attrs.get('code', getattr(self.instance, 'code', None))
        clash = Question.objects.filter(version=version, code=code)
        if self.instance:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError({'code': 'Ce code existe déjà dans cette version.'})
        return attrs

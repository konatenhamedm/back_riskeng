from rest_framework import serializers

from apps.accounts.infrastructure.models import User
from apps.common.roles import Role
from apps.directory.infrastructure.models import Organization, Site
from apps.directory.interfaces.serializers import SiteBriefSerializer
from apps.missions.domain import workflow
from apps.questionnaires.infrastructure.models import ActivityModule, QuestionnaireVersion
from apps.missions.infrastructure.models import (Mission, MissionOrganization, MissionSite, OrgRole, PriorityScale, PriorityScaleLevel,
                                                 SiteDependency, Visit, VisitParticipant)


class PriorityScaleLevelSerializer(serializers.ModelSerializer):
    class Meta:
        model = PriorityScaleLevel
        fields = ['priority', 'label', 'color', 'target_days', 'requires_same_day_alert']


class PriorityScaleSerializer(serializers.ModelSerializer):
    levels = PriorityScaleLevelSerializer(many=True)

    class Meta:
        model = PriorityScale
        fields = ['id', 'name', 'is_default', 'levels']

    def validate_levels(self, levels):
        prios = sorted(l['priority'] for l in levels)
        if self.instance is None and prios != ['P1', 'P2', 'P3', 'P4']:
            raise serializers.ValidationError('Le barème doit définir exactement P1, P2, P3 et P4.')
        if len(set(prios)) != len(prios):
            raise serializers.ValidationError('Une priorité ne peut figurer qu’une fois.')
        return levels

    def create(self, data):
        levels = data.pop('levels')
        scale = PriorityScale.objects.create(**data)
        PriorityScaleLevel.objects.bulk_create([PriorityScaleLevel(scale=scale, **l) for l in levels])
        if scale.is_default:
            PriorityScale.objects.exclude(pk=scale.pk).update(is_default=False)
        return scale

    def update(self, instance, data):
        """Un changement de barème ne modifie pas les échéances déjà émises : il s'applique aux calculs futurs."""
        levels = data.pop('levels', None)
        for k, v in data.items():
            setattr(instance, k, v)
        instance.save()
        if levels is not None:
            for l in levels:
                PriorityScaleLevel.objects.filter(scale=instance, priority=l['priority']).update(**{k: v for k, v in l.items() if k != 'priority'})
        if instance.is_default:
            PriorityScale.objects.exclude(pk=instance.pk).update(is_default=False)
        return instance


class MissionOrganizationSerializer(serializers.ModelSerializer):
    organization = serializers.PrimaryKeyRelatedField(queryset=Organization.objects.all())
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    role_label = serializers.CharField(source='get_role_display', read_only=True)

    class Meta:
        model = MissionOrganization
        fields = ['organization', 'organization_name', 'role', 'role_label']


class MissionSerializer(serializers.ModelSerializer):
    organizations = MissionOrganizationSerializer(many=True, required=False)
    mandant_name = serializers.CharField(source='mandant.name', read_only=True)
    insured_name = serializers.CharField(source='insured.name', read_only=True)
    manager_name = serializers.CharField(source='manager.full_name', read_only=True)
    site_count = serializers.IntegerField(read_only=True, default=0)
    validated_count = serializers.IntegerField(read_only=True, default=0)
    is_multi_site = serializers.SerializerMethodField()
    reference = serializers.CharField(required=False, allow_blank=True)
    priority_scale = serializers.PrimaryKeyRelatedField(queryset=PriorityScale.objects.all(), required=False, allow_null=True)
    can_manage = serializers.SerializerMethodField()

    class Meta:
        model = Mission
        fields = ['id', 'reference', 'object', 'mandant', 'mandant_name', 'insured', 'insured_name', 'start_date', 'end_date', 'manager',
                  'manager_name', 'status', 'priority_scale', 'parent_mission', 'cutoff_date', 'organizations', 'site_count',
                  'validated_count', 'is_multi_site', 'can_manage']
        read_only_fields = ['id', 'status', 'parent_mission']

    def get_is_multi_site(self, obj) -> bool:
        return (getattr(obj, 'site_count', None) or obj.mission_sites.count()) > 1

    def get_can_manage(self, obj) -> bool:
        from apps.missions.application.access import can_manage_mission
        return can_manage_mission(self.context['request'].user, obj)

    def validate_manager(self, user):
        if user.role not in (Role.ADMIN, Role.REVIEWER) or not user.is_active:
            raise serializers.ValidationError('Le responsable doit être un relecteur ou un administrateur actif.')
        return user

    def validate(self, attrs):
        start = attrs.get('start_date', getattr(self.instance, 'start_date', None))
        end = attrs.get('end_date', getattr(self.instance, 'end_date', None))
        if start and end and end < start:
            raise serializers.ValidationError({'end_date': 'La fin doit être postérieure au début.'})
        return attrs


class MissionSiteSerializer(serializers.ModelSerializer):
    site = SiteBriefSerializer(read_only=True)
    site_id = serializers.PrimaryKeyRelatedField(source='site', queryset=Site.objects.all(), write_only=True)
    engineer = serializers.PrimaryKeyRelatedField(queryset=User.objects.filter(role=Role.ENGINEER, is_active=True), required=False, allow_null=True)
    engineer_name = serializers.CharField(source='engineer.full_name', read_only=True, default=None)
    mission_reference = serializers.CharField(source='mission.reference', read_only=True)
    mission_object = serializers.CharField(source='mission.object', read_only=True)
    visit_count = serializers.IntegerField(read_only=True, default=0)
    questionnaire_version = serializers.PrimaryKeyRelatedField(queryset=QuestionnaireVersion.objects.all(), required=False, allow_null=True)
    questionnaire_label = serializers.SerializerMethodField()
    activity_modules = serializers.PrimaryKeyRelatedField(queryset=ActivityModule.objects.all(), many=True, required=False)
    question_count = serializers.SerializerMethodField()
    allowed_transitions = serializers.SerializerMethodField()

    class Meta:
        model = MissionSite
        fields = ['id', 'mission', 'mission_reference', 'mission_object', 'site', 'site_id', 'engineer', 'engineer_name', 'status', 'selected_in_scope',
                  'questionnaire_version', 'questionnaire_label', 'activity_modules', 'question_count', 'submitted_at', 'validated_at', 'retained_report_version', 'visit_count', 'allowed_transitions']
        read_only_fields = ['id', 'mission', 'status', 'submitted_at', 'validated_at', 'retained_report_version']

    def get_questionnaire_label(self, obj) -> str | None:
        return str(obj.questionnaire_version) if obj.questionnaire_version_id else None

    def get_question_count(self, obj) -> int:
        from apps.missions.application.questions import applicable_questions
        return applicable_questions(obj).count()

    def get_allowed_transitions(self, obj) -> list[str]:
        u = self.context['request'].user
        reviewer = u.role == Role.REVIEWER and obj.mission.manager_id == u.id
        return [t for t in workflow.allowed_targets(obj.status)
                if workflow.can_transition(obj.status, t, is_assigned_engineer=obj.engineer_id == u.id, is_reviewer=reviewer, can_sign=u.can_sign_technical_opinion)]


class VisitParticipantSerializer(serializers.ModelSerializer):
    class Meta:
        model = VisitParticipant
        fields = ['id', 'name', 'function', 'organization', 'user']
        read_only_fields = ['id']


class VisitSerializer(serializers.ModelSerializer):
    participants = VisitParticipantSerializer(many=True, required=False)

    class Meta:
        model = Visit
        fields = ['id', 'mission_site', 'visited_on', 'restrictions', 'is_follow_up', 'participants']
        read_only_fields = ['id', 'mission_site', 'is_follow_up']


class SiteDependencySerializer(serializers.ModelSerializer):
    from_site_name = serializers.CharField(source='from_site.name', read_only=True)
    to_site_name = serializers.CharField(source='to_site.name', read_only=True)

    class Meta:
        model = SiteDependency
        fields = ['id', 'from_site', 'from_site_name', 'to_site', 'to_site_name', 'kind', 'description', 'assumptions', 'delay_days', 'fallback_capacity']
        read_only_fields = ['id']

    def validate(self, attrs):
        if attrs.get('from_site') and attrs.get('from_site') == attrs.get('to_site'):
            raise serializers.ValidationError('Une dépendance relie deux sites distincts.')
        return attrs


class TransitionSerializer(serializers.Serializer):
    target = serializers.ChoiceField(choices=[c for c in ['IN_PROGRESS', 'SUBMITTED', 'TO_COMPLETE', 'VALIDATED', 'PUBLISHED']])


class DuplicateSerializer(serializers.Serializer):
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    object = serializers.CharField(required=False, allow_blank=True)


class OrgRoleChoices:
    values = OrgRole.values

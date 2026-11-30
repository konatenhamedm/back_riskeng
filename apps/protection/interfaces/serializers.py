from rest_framework import serializers

from apps.protection.domain_checks import evaluate
from apps.protection.infrastructure.models import ClaimHistory, Interview, ProtectionCheck, WaterAutonomyCheck


class WaterSerializer(serializers.ModelSerializer):
    calc = serializers.SerializerMethodField()

    class Meta:
        model = WaterAutonomyCheck
        fields = ['id', 'mission_site', 'measure_point', 'usable_volume_m3', 'flow_m3h', 'limits', 'instrument_ref', 'measured_on', 'calc']
        read_only_fields = ['id', 'mission_site']

    def get_calc(self, o):
        r = self.context['registry'].compute('WATER_AUTONOMY', {'volume_utile': o.usable_volume_m3, 'debit': o.flow_m3h}).as_dict()
        r['measure_point'] = o.measure_point
        r['limits'] = o.limits           # le point de mesure et ses limites accompagnent toujours le résultat
        return r


def _same_site_evidence(ms, ev):
    if ev is not None and ev.mission_site_id != ms.pk:
        raise serializers.ValidationError({'evidence': "La preuve doit appartenir à ce dossier."})


class ProtectionSerializer(serializers.ModelSerializer):
    result_label = serializers.CharField(source='get_result_display', read_only=True)
    kind_label = serializers.CharField(source='get_kind_display', read_only=True)
    derived = serializers.SerializerMethodField()

    class Meta:
        model = ProtectionCheck
        fields = ['id', 'mission_site', 'kind', 'kind_label', 'criterion', 'compare', 'required_value', 'measured_value', 'unit', 'instrument_ref', 'measured_on', 'result', 'result_label', 'derived', 'comment', 'evidence']
        read_only_fields = ['id', 'mission_site']

    def get_derived(self, o):
        return o.required_value is not None and o.measured_value is not None       # résultat calculé (non modifiable) ou saisi

    def validate(self, a):
        cur = self.instance
        g = lambda k, d=None: a[k] if k in a else getattr(cur, k, d)           # noqa: E731
        a['result'] = evaluate(g('compare', 'GTE'), g('required_value'), g('measured_value'), g('result', 'NOT_ASSESSED'))
        if 'evidence' in a and (cur or self.context.get('site')):
            _same_site_evidence(cur.mission_site if cur else self.context['site'], a['evidence'])
        return a


class ClaimSerializer(serializers.ModelSerializer):
    class Meta:
        model = ClaimHistory
        fields = ['id', 'site', 'recorded_in', 'occurred_on', 'cause', 'amount_fcfa', 'consequences', 'follow_up', 'source', 'to_confirm']
        read_only_fields = ['id', 'site', 'recorded_in']


class InterviewSerializer(serializers.ModelSerializer):
    corroboration_label = serializers.CharField(source='get_corroboration_display', read_only=True)

    class Meta:
        model = Interview
        fields = ['id', 'mission_site', 'interviewee', 'function', 'held_on', 'statement', 'corroboration', 'corroboration_label', 'evidence']
        read_only_fields = ['id', 'mission_site']

    def validate(self, a):
        cur = self.instance
        if 'evidence' in a and (cur or self.context.get('site')):
            _same_site_evidence(cur.mission_site if cur else self.context['site'], a['evidence'])
        return a

from rest_framework import serializers

from apps.valuation.application import calc as vcalc
from apps.valuation.infrastructure.models import Building, CapitalReconciliation, Category, Equipment, StockItem


class LineSerializer(serializers.ModelSerializer):
    zone_name = serializers.CharField(source='zone.name', read_only=True, default=None)
    calc = serializers.SerializerMethodField()
    category = serializers.SerializerMethodField()

    def get_category(self, o) -> str:
        return vcalc.category_of(o)


class BuildingSerializer(LineSerializer):
    class Meta:
        model = Building
        fields = ['id', 'mission_site', 'zone', 'zone_name', 'name', 'ownership', 'included_in_capital', 'source', 'price_date', 'assumptions', 'retained_surface_m2',
                  'unit_rebuild_cost', 'ancillary_costs', 'basis', 'vat_included', 'exclusions', 'category', 'calc']
        read_only_fields = ['id', 'mission_site']

    def get_calc(self, o):
        return vcalc.building_calc(self.context['registry'], o).as_dict()


class EquipmentSerializer(LineSerializer):
    class Meta:
        model = Equipment
        fields = ['id', 'mission_site', 'zone', 'zone_name', 'name', 'ownership', 'included_in_capital', 'source', 'price_date', 'assumptions', 'quantity', 'unit_price_fx',
                  'currency', 'fx_rate', 'fx_source', 'fx_date', 'ancillary_fcfa', 'category', 'calc']
        read_only_fields = ['id', 'mission_site']

    def get_calc(self, o):
        return vcalc.equipment_calc(self.context['registry'], o).as_dict()


class StockSerializer(LineSerializer):
    class Meta:
        model = StockItem
        fields = ['id', 'mission_site', 'zone', 'zone_name', 'name', 'ownership', 'included_in_capital', 'source', 'price_date', 'assumptions', 'quantity', 'unit_cost_visit',
                  'unit_cost_peak', 'retained_basis', 'category', 'calc']
        read_only_fields = ['id', 'mission_site']

    def get_calc(self, o):
        c = vcalc.stock_calcs(self.context['registry'], o)
        return {**c['retained'].as_dict(), 'visit_day': c['visit_day'].as_dict(), 'peak': c['peak'].as_dict()}


class ReconciliationWriteSerializer(serializers.Serializer):
    declared = serializers.DecimalField(max_digits=24, decimal_places=4, required=False, allow_null=True)
    is_reviewed = serializers.BooleanField(required=False)
    bases_comparable = serializers.BooleanField(required=False, allow_null=True)
    comparability_note = serializers.CharField(required=False, allow_blank=True)

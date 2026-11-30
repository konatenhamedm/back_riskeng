from decimal import Decimal

from rest_framework.renderers import JSONRenderer
from rest_framework.utils.encoders import JSONEncoder

from apps.formulas.domain.engine import plain


class DecimalSafeEncoder(JSONEncoder):
    """Les décimaux sortent en chaînes exactes (« 225000000 », « -12.1951219512 ») : jamais en flottant JSON, pour ne perdre aucune précision."""

    def default(self, obj):
        if isinstance(obj, Decimal):
            return plain(obj)
        return super().default(obj)


class DecimalSafeJSONRenderer(JSONRenderer):
    encoder_class = DecimalSafeEncoder

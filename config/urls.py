from django.conf import settings
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

admin.site.site_header = "RISKENG — Administration"


def health(_request):
    """Vivacité : le processus répond (pas de dépendance externe)."""
    return JsonResponse({'status': 'ok'})


def ready(_request):
    """Disponibilité : base de données joignable ET stockage des pièces inscriptible. Utilisé par l'orchestrateur et la supervision."""
    import tempfile
    from django.db import connection
    checks = {}
    try:
        with connection.cursor() as c:
            c.execute('SELECT 1')
        checks['database'] = 'ok'
    except Exception:  # noqa: BLE001
        checks['database'] = 'error'
    try:
        settings.PRIVATE_MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=settings.PRIVATE_MEDIA_ROOT):
            pass
        checks['storage'] = 'ok'
    except Exception:  # noqa: BLE001
        checks['storage'] = 'error'
    ok = all(v == 'ok' for v in checks.values())
    return JsonResponse({'status': 'ok' if ok else 'degraded', **checks}, status=200 if ok else 503)


@api_view(['GET'])
@permission_classes([AllowAny])
def api_root(request):
    """Index de l'API : point d'entrée pour découvrir les ressources."""
    base = request.build_absolute_uri('/api/v1/')
    names = ['auth/login', 'auth/me', 'directory', 'missions', 'catalogue', 'inspection', 'evidence', 'actions', 'valuation',
             'pe', 'protection', 'formulas', 'reporting', 'quality', 'imports', 'ops', 'portal', 'hr']
    return Response({'name': "RISKENG API", 'version': 'v1', 'docs': request.build_absolute_uri('/api/docs/'),
                     'login': base + 'auth/login/', 'resources': {n: base + n + '/' for n in names}})


urlpatterns = [
    path('api/v1/', api_root, name='api-root'),
    path('api/health/', health, name='health'),
    path('api/ready/', ready, name='ready'),
    path('admin/', admin.site.urls),
    path('api/v1/auth/', include('apps.accounts.urls')),
    path('api/v1/directory/', include('apps.directory.urls')),
    path('api/v1/imports/', include('apps.imports.urls')),
    path('api/v1/catalogue/', include('apps.questionnaires.urls')),
    path('api/v1/', include('apps.missions.urls')),
    path('api/v1/inspection/', include('apps.inspections.urls')),
    path('api/v1/formulas/', include('apps.formulas.urls')),
    path('api/v1/valuation/', include('apps.valuation.urls')),
    path('api/v1/pe/', include('apps.business_interruption.urls')),
    path('api/v1/protection/', include('apps.protection.urls')),
    path('api/v1/ops/', include('apps.ops.urls')),
    path('api/v1/quality/', include('apps.quality.urls')),
    path('api/v1/reporting/', include('apps.reporting.urls')),
    path('api/v1/actions/', include('apps.actions.urls')),
    path('api/v1/evidence/', include('apps.evidence.urls')),
    path('api/v1/portal/', include('apps.portal.urls')),
    path('api/v1/hr/', include('apps.hr.urls')),
]

if settings.API_DOCS_ENABLED:   # Swagger/Redoc : actifs en DEBUG et en environnement de test (API_DOCS_ENABLED=True)
    urlpatterns += [
        path('api/schema/', SpectacularAPIView.as_view(permission_classes=[]), name='schema'),
        path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema', permission_classes=[]), name='swagger-ui'),
        path('api/redoc/', SpectacularRedocView.as_view(url_name='schema', permission_classes=[]), name='redoc'),
    ]

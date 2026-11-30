from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('controls', views.ControlViewSet, basename='control')
router.register('measurements', views.MeasurementViewSet, basename='measurement')
router.register('zones', views.ZoneViewSet, basename='zone')
router.register('accepted-limits', views.AcceptedLimitViewSet, basename='accepted-limit')
urlpatterns = router.urls

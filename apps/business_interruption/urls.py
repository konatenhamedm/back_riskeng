from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('margin', views.MarginViewSet, basename='margin')
router.register('scenarios', views.ScenarioViewSet, basename='scenario')
router.register('periods', views.PeriodViewSet, basename='period')
urlpatterns = router.urls

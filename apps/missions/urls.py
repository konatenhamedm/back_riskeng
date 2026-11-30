from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('priority-scales', views.PriorityScaleViewSet, basename='priority-scale')
router.register('missions', views.MissionViewSet, basename='mission')
router.register('mission-sites', views.MissionSiteViewSet, basename='mission-site')
urlpatterns = router.urls

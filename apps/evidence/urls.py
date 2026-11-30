from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('', views.EvidenceViewSet, basename='evidence')
urlpatterns = router.urls

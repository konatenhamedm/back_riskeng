from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('water', views.WaterViewSet, basename='water')
router.register('checks', views.ProtectionCheckViewSet, basename='protection-check')
router.register('claims', views.ClaimViewSet, basename='claim')
router.register('interviews', views.InterviewViewSet, basename='interview')
urlpatterns = router.urls

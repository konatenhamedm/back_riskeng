from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('buildings', views.BuildingViewSet, basename='building')
router.register('equipment', views.EquipmentViewSet, basename='equipment')
router.register('stocks', views.StockViewSet, basename='stock')
router.register('capitals', views.CapitalViewSet, basename='capital')
urlpatterns = router.urls

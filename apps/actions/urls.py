from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('', views.ActionViewSet, basename='action')
urlpatterns = router.urls

from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('exports', views.ExportViewSet, basename='ops-export')
urlpatterns = router.urls

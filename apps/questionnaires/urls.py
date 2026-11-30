from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('themes', views.ThemeViewSet, basename='theme')
router.register('modules', views.ActivityModuleViewSet, basename='activity-module')
router.register('versions', views.VersionViewSet, basename='questionnaire-version')
router.register('questions', views.QuestionViewSet, basename='question')
urlpatterns = router.urls

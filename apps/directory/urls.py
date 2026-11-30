from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('organizations', views.OrganizationViewSet, basename='organization')
router.register('sites', views.SiteViewSet, basename='site')
router.register('contacts', views.ContactViewSet, basename='contact')
urlpatterns = router.urls

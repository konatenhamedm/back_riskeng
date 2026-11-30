from django.urls import path
from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('shares', views.ShareViewSet, basename='portal-share')
urlpatterns = [
    path('open/', views.PortalOpenView.as_view(), name='portal-open'),
    path('download/', views.PortalDownloadView.as_view(), name='portal-download'),
] + router.urls

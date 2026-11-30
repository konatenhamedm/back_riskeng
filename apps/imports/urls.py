from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('jobs', views.ImportJobViewSet, basename='import-job')
from django.urls import path

urlpatterns = [path('template/', views.TemplateDownloadView.as_view(), name='import-template'), *router.urls]

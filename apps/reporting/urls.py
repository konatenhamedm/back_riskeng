from django.urls import path
from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('reports', views.ReportViewSet, basename='report')
router.register('templates', views.TemplateViewSet, basename='report-template')
router.register('stamps', views.StampViewSet, basename='stamp')
urlpatterns = [path('perimeter/', views.PerimeterView.as_view(), name='report-perimeter'), *router.urls]

from django.urls import path
from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('formulas', views.FormulaViewSet, basename='formula')
router.register('parameters', views.ParameterViewSet, basename='parameter')
urlpatterns = [path('evaluate/', views.EvaluateView.as_view(), name='formula-evaluate'), path('meta/', views.MetaView.as_view(), name='formula-meta'), *router.urls]

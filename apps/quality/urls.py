from django.urls import path

from .interfaces import views

urlpatterns = [
    path('dashboard/', views.DashboardView.as_view(), name='quality-dashboard'),
    path('drilldown/', views.DrilldownView.as_view(), name='quality-drilldown'),
    path('anomalies/', views.AnomaliesView.as_view(), name='quality-anomalies'),
]

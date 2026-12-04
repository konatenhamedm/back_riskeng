from django.urls import path
from rest_framework.routers import DefaultRouter

from .interfaces import company_views, views

router = DefaultRouter()
router.register('organizations', views.OrganizationListViewSet, basename='hr-organization')
router.register('employees', views.EmployeeViewSet, basename='hr-employee')
router.register('dashboard', company_views.HrDashboardViewSet, basename='hr-dashboard')
router.register('sites', company_views.SiteListViewSet, basename='hr-site')
router.register('reports', company_views.PublishedReportViewSet, basename='hr-report')
router.register('actions', company_views.ActionPlanViewSet, basename='hr-action')
router.register('accesses', views.HrAccessViewSet, basename='hr-access')
urlpatterns = [path('me/', views.MyEmployeeProfileView.as_view(), name='hr-me'), *router.urls]

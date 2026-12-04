from django.urls import path
from rest_framework.routers import DefaultRouter

from .interfaces import views

router = DefaultRouter()
router.register('organizations', views.OrganizationListViewSet, basename='hr-organization')
router.register('employees', views.EmployeeViewSet, basename='hr-employee')
router.register('accesses', views.HrAccessViewSet, basename='hr-access')
urlpatterns = [path('me/', views.MyEmployeeProfileView.as_view(), name='hr-me'), *router.urls]

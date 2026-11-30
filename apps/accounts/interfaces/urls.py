from django.urls import path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from . import views


class ThrottledTokenRefreshView(TokenRefreshView):
    permission_classes = []
    throttle_scope = 'token_refresh'


router = DefaultRouter()
router.register('users', views.UserViewSet, basename='user')
router.register('invitations', views.InvitationViewSet, basename='invitation')
router.register('audit', views.AuditLogViewSet, basename='audit')

urlpatterns = [
    path('login/', views.LoginView.as_view(), name='auth-login'),
    path('token/refresh/', ThrottledTokenRefreshView.as_view(), name='token-refresh'),
    path('me/', views.MeView.as_view(), name='auth-me'),
    path('accept-invitation/', views.AcceptInvitationView.as_view(), name='accept-invitation'),
    path('password-reset/', views.PasswordResetRequestView.as_view(), name='password-reset'),
    path('password-reset/confirm/', views.PasswordResetConfirmView.as_view(), name='password-reset-confirm'),
    path('change-password/', views.ChangePasswordView.as_view(), name='change-password'),
    path('mfa/setup/', views.MfaSetupView.as_view(), name='mfa-setup'),
    path('mfa/enable/', views.MfaEnableView.as_view(), name='mfa-enable'),
    *router.urls,
]

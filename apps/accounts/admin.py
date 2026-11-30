from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class RiseingUserAdmin(UserAdmin):
    ordering = ('last_name',)
    list_display = ('email', 'last_name', 'first_name', 'role', 'can_sign_technical_opinion', 'is_active')
    list_filter = ('role', 'is_active')
    search_fields = ('email', 'last_name', 'first_name')
    fieldsets = (
        (None, {'fields': ('email', 'password')}),
        ('Identité', {'fields': ('first_name', 'last_name', 'phone')}),
        ('Droits', {'fields': ('role', 'can_sign_technical_opinion', 'signature_name', 'is_active', 'is_staff', 'is_superuser')}),
        ('Sécurité', {'fields': ('mfa_enabled', 'session_epoch', 'last_login')}),
    )
    add_fieldsets = ((None, {'classes': ('wide',), 'fields': ('email', 'first_name', 'last_name', 'role', 'password1', 'password2')}),)


from .models import AuditLog  # noqa: E402


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('occurred_at', 'actor_email', 'action', 'object_type', 'object_id', 'ip')
    list_filter = ('action',)
    readonly_fields = [f.name for f in AuditLog._meta.fields]

    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False

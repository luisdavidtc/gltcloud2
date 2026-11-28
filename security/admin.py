from django.contrib import admin

from .models import ModuloProtegido, SecurityAccessLog, SecurityAuthorization, SecurityToken


@admin.register(ModuloProtegido)
class ModuloProtegidoAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'codigo', 'requiere_token', 'actualizado_en', 'actualizado_por')
    list_editable = ('requiere_token',)
    search_fields = ('nombre', 'codigo')


@admin.register(SecurityToken)
class SecurityTokenAdmin(admin.ModelAdmin):
    list_display = ('usuario', 'modulo', 'estado', 'creado_en', 'expira_en', 'intentos_fallidos')
    list_filter = ('modulo', 'usado')
    search_fields = ('usuario__username', 'usuario__email')
    readonly_fields = [f.name for f in SecurityToken._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(SecurityAuthorization)
class SecurityAuthorizationAdmin(admin.ModelAdmin):
    list_display = ('usuario', 'modulo', 'autorizado_en', 'expira_en')
    list_filter = ('modulo',)
    search_fields = ('usuario__username',)
    readonly_fields = [f.name for f in SecurityAuthorization._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(SecurityAccessLog)
class SecurityAccessLogAdmin(admin.ModelAdmin):
    list_display = ('fecha_hora', 'usuario_username', 'modulo_codigo', 'resultado', 'ip')
    list_filter = ('resultado', 'modulo')
    search_fields = ('usuario_username', 'modulo_codigo', 'ip')
    readonly_fields = [f.name for f in SecurityAccessLog._meta.fields]

    def has_add_permission(self, request):
        return False

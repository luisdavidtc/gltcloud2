"""
Configuración del admin para la app sales.
"""

from django.contrib import admin

from .models import CuponDescuento, Sale, SaleItem, SalePayment


class SaleItemInline(admin.TabularInline):
    model = SaleItem
    extra = 0
    readonly_fields = ('subtotal',)


class SalePaymentInline(admin.TabularInline):
    model = SalePayment
    extra = 0


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = ('id', 'empresa', 'cliente', 'vendedor', 'fecha', 'total', 'metodo_pago', 'ganancia', 'estado')
    list_filter = ('empresa', 'estado', 'metodo_pago', 'fecha')
    search_fields = ('cliente__nombre', 'cliente__apellido', 'cliente__documento')
    date_hierarchy = 'fecha'
    inlines = [SaleItemInline, SalePaymentInline]


@admin.register(SaleItem)
class SaleItemAdmin(admin.ModelAdmin):
    list_display = ('venta', 'producto', 'cantidad', 'precio_unitario', 'subtotal')
    search_fields = ('producto__nombre',)


@admin.register(SalePayment)
class SalePaymentAdmin(admin.ModelAdmin):
    list_display = ('venta', 'metodo_pago', 'valor')
    list_filter = ('metodo_pago',)


@admin.register(CuponDescuento)
class CuponDescuentoAdmin(admin.ModelAdmin):
    # La administración global de códigos se reserva al superusuario.
    list_display = ('codigo', 'empresa', 'porcentaje', 'activo', 'vence_en', 'usos', 'max_usos')
    list_filter = ('empresa', 'activo')
    search_fields = ('codigo',)
    readonly_fields = ('usos',)

    def save_model(self, request, obj, form, change):
        if change:
            # Nunca sobrescribir el contador leído antes de una redención.
            campos = list(form.changed_data)
            if campos:
                obj.save(update_fields=campos)
        else:
            super().save_model(request, obj, form, change)

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

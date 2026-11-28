from django.contrib import admin

from .models import PedidoOnline, PedidoOnlineEvento, PedidoOnlineItem, TiendaConfig


@admin.register(TiendaConfig)
class TiendaConfigAdmin(admin.ModelAdmin):
    list_display = ('empresa', 'publicada', 'permite_recogida', 'permite_envio')
    list_filter = ('publicada',)
    exclude = ('mostrar_agotados',)


class ItemInline(admin.TabularInline):
    model = PedidoOnlineItem
    extra = 0
    readonly_fields = ('producto', 'nombre', 'codigo', 'cantidad', 'precio_unitario', 'subtotal')
    can_delete = False


@admin.register(PedidoOnline)
class PedidoOnlineAdmin(admin.ModelAdmin):
    list_display = ('numero', 'empresa', 'cliente_nombre', 'estado', 'total', 'venta', 'fecha_creacion')
    list_filter = ('estado', 'empresa')
    search_fields = ('cliente_nombre', 'cliente_telefono')
    readonly_fields = ('token', 'venta', 'stock_reservado', 'subtotal', 'total')
    inlines = [ItemInline]


admin.site.register(PedidoOnlineEvento)

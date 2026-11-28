from django.contrib import admin

from .models import (
    AdjuntoCompra, Compra, CuentaPorPagar, EventoCompra, ItemCompra, ItemOrdenCompra, ItemRecepcion,
    OrdenCompra, RecepcionMercancia,
)


class ItemCompraInline(admin.TabularInline):
    model = ItemCompra
    extra = 0


class AdjuntoCompraInline(admin.TabularInline):
    model = AdjuntoCompra
    extra = 0


@admin.register(Compra)
class CompraAdmin(admin.ModelAdmin):
    list_display = ('numero', 'proveedor', 'empresa', 'estado', 'forma_pago', 'estado_pago', 'total', 'fecha')
    list_filter = ('estado', 'forma_pago', 'estado_pago', 'empresa')
    search_fields = ('numero_factura_proveedor', 'proveedor__razon_social', 'proveedor__nombre_comercial')
    inlines = [ItemCompraInline, AdjuntoCompraInline]


@admin.register(CuentaPorPagar)
class CuentaPorPagarAdmin(admin.ModelAdmin):
    list_display = ('compra', 'estado', 'valor_total', 'saldo_pendiente', 'fecha_vencimiento')
    list_filter = ('estado',)


class ItemOrdenCompraInline(admin.TabularInline):
    model = ItemOrdenCompra
    extra = 0


@admin.register(OrdenCompra)
class OrdenCompraAdmin(admin.ModelAdmin):
    list_display = ('numero', 'proveedor', 'empresa', 'estado', 'total', 'fecha')
    list_filter = ('estado', 'empresa')
    search_fields = ('numero', 'proveedor__razon_social', 'proveedor__nombre_comercial')
    inlines = [ItemOrdenCompraInline]


class ItemRecepcionInline(admin.TabularInline):
    model = ItemRecepcion
    extra = 0


@admin.register(RecepcionMercancia)
class RecepcionMercanciaAdmin(admin.ModelAdmin):
    list_display = ('numero', 'orden', 'proveedor', 'empresa', 'estado', 'fecha_recepcion')
    list_filter = ('estado', 'empresa')
    search_fields = ('numero', 'numero_factura_proveedor', 'orden__numero')
    inlines = [ItemRecepcionInline]


@admin.register(EventoCompra)
class EventoCompraAdmin(admin.ModelAdmin):
    list_display = ('orden', 'accion', 'usuario', 'fecha')
    list_filter = ('accion',)

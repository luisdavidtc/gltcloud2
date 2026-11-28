"""
Configuración del admin para la app inventory.
"""

from django.contrib import admin

from .models import CargoAdicionalCompra, Category, Product


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'empresa', 'descripcion')
    list_filter = ('empresa',)
    search_fields = ('nombre',)


class CargoAdicionalCompraInline(admin.TabularInline):
    model = CargoAdicionalCompra
    extra = 0


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'codigo', 'empresa', 'categoria', 'precio_venta', 'stock', 'stock_minimo')
    list_filter = ('empresa', 'categoria', 'marca', 'tipo_iva_compra', 'tipo_iva_venta')
    search_fields = ('nombre', 'codigo', 'codigo_barras', 'marca', 'modelo')
    inlines = [CargoAdicionalCompraInline]

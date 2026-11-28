from django.core.exceptions import PermissionDenied
from core.modulos import empresa_tiene_modulo
from clients.models import ClienteEmpresa
from inventory.models import ProductoEmpresa
from .access import exigir
from .services import documento, validar_convertible

def contexto_pos(request):
    pk = request.POST.get('cotizacion_id') if request.method == 'POST' else request.GET.get('cotizacion')
    if not pk: return {}
    empresa = exigir(request, 'convertir_cotizacion')
    if not empresa_tiene_modulo(empresa, 'ventas'):
        raise PermissionDenied('Ventas no está activo.')
    cot = documento(request, pk)
    validar_convertible(cot)
    ce = ClienteEmpresa.objects.filter(empresa=empresa, cliente=cot.cliente, activo=True).first()
    if ce is None: raise PermissionDenied('Cliente no disponible.')
    productos = []
    for linea in cot.detalles.select_related('producto'):
        pe = ProductoEmpresa.objects.filter(empresa=empresa, producto=linea.producto, activo=True).first()
        if pe is None: raise PermissionDenied('Producto no disponible.')
        productos.append({'id':linea.producto_id, 'nombre':linea.descripcion, 'codigo':linea.producto.codigo,
            'cantidad':linea.cantidad, 'precio_venta':str(linea.precio_unitario),
            'precio_compra':str(pe.precio_compra), 'stock':pe.stock, 'iva_porcentaje':str(linea.iva_porcentaje), 'imagen':None})
    return {'cotizacion_id':cot.pk, 'cotizacion_inicial':{
        'cliente':{'id':cot.cliente_id, 'nombre':cot.cliente.nombre_completo, 'documento':cot.cliente.documento,
            'cupo_disponible':str(ce.limite_credito-ce.saldo_utilizado), 'limite_credito':str(ce.limite_credito)},
        'productos':productos, 'descuento':str(cot.descuento_porcentaje), 'observaciones':cot.observaciones}}

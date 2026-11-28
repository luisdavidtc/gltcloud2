from dataclasses import dataclass
from unicodedata import combining, normalize

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_safe

from accounts.decorators import privilegio_concedido, rol_efectivo
from core.modulos import modulos_activos_codigos, requiere_modulo
from security.decorators import requiere_acceso_seguro

from .permissions import contabilidad_required


@dataclass(frozen=True)
class Documento:
    sigla: str
    nombre: str
    grupo: str
    modulo: str
    destino: str
    accion: str = 'Capturar'
    requiere_autorizacion_operativa: bool = False


DOCUMENTOS = (
    Documento('AC', 'Asiento contable', 'Contabilidad', 'contabilidad', 'accounting:asientos_crear'),
    Documento('CC', 'Comprobante contable', 'Contabilidad', 'contabilidad', 'accounting:comprobantes_crear'),
    Documento('CB', 'Conciliación bancaria', 'Tesorería', 'contabilidad', 'accounting:conciliacion_crear'),
    Documento('TB', 'Traslado bancario', 'Tesorería', 'contabilidad', 'accounting:bancos_traslado'),
    Documento('POS', 'Venta POS', 'Ventas', 'ventas', 'sales:sale_create', requiere_autorizacion_operativa=True),
    Documento('NV', 'Notas de crédito y débito de venta', 'Ventas', 'ventas', 'sales:sale_list',
              'Elegir venta', True),
    Documento('COT', 'Cotización', 'Ventas', 'ventas', 'cotizaciones:crear', requiere_autorizacion_operativa=True),
    Documento('FC', 'Factura de compra', 'Compras', 'compras', 'purchases:purchase_create', requiere_autorizacion_operativa=True),
    Documento('OC', 'Orden de compra', 'Compras', 'compras', 'purchases:orden_create', requiere_autorizacion_operativa=True),
    Documento('RM', 'Recepción de mercancía', 'Compras', 'compras', 'purchases:orden_list', 'Elegir orden', True),
    Documento('AI', 'Ajuste de inventario', 'Inventario', 'inventario', 'inventory:ajuste_create', requiere_autorizacion_operativa=True),
    Documento('TI', 'Traslado entre sucursales', 'Inventario', 'inventario', 'inventory:traslado_create', requiere_autorizacion_operativa=True),
    Documento('EB', 'Traslado entre bodegas', 'Inventario', 'inventario', 'inventory:bodega_trasladar', requiere_autorizacion_operativa=True),
    Documento('CF', 'Conteo físico', 'Inventario', 'inventario', 'inventory:conteo_list', 'Abrir conteos', True),
    Documento('ING', 'Registro de ingreso', 'Tesorería', 'ingresos', 'ingresos_egresos:ingreso_create', requiere_autorizacion_operativa=True),
    Documento('EGR', 'Registro de egreso', 'Tesorería', 'egresos', 'ingresos_egresos:gasto_create', requiere_autorizacion_operativa=True),
    Documento('CR', 'Registro de crédito', 'Cartera', 'creditos', 'creditos:credito_registrar', requiere_autorizacion_operativa=True),
    Documento('AB', 'Abono de crédito', 'Cartera', 'creditos', 'creditos:credito_list', 'Elegir crédito', True),
    Documento('NN', 'Novedad de nómina', 'Nómina', 'nomina', 'nomina:novedad_create'),
    Documento('OS', 'Orden de servicio', 'Servicio técnico', 'reparaciones', 'repairs:order_create', requiere_autorizacion_operativa=True),
)


def texto_busqueda(texto):
    return ''.join(letra for letra in normalize('NFKD', texto.casefold()) if not combining(letra))


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
@require_safe
def capturar_documentos(request):
    activos = modulos_activos_codigos(request)
    # La entrada a Contabilidad limita los roles ordinarios a admin y contador.
    # Los destinos aplican sus propios permisos y verificaciones al abrirse.
    acceso_operativo = (
        request.user.is_superuser
        or privilegio_concedido(request)
        or rol_efectivo(request) == 'admin'
    )
    documentos = [
        documento for documento in DOCUMENTOS
        if documento.modulo in activos
        and (acceso_operativo or not documento.requiere_autorizacion_operativa)
    ]
    grupos = list(dict.fromkeys(documento.grupo for documento in documentos))
    grupo = request.GET.get('grupo', '')
    if grupo not in grupos:
        grupo = ''
    consulta = request.GET.get('q', '').strip()[:100]
    terminos = texto_busqueda(consulta).split()
    filas = []
    for documento in documentos:
        texto = texto_busqueda(f'{documento.sigla} {documento.nombre} {documento.grupo}')
        if (not grupo or documento.grupo == grupo) and all(termino in texto for termino in terminos):
            filas.append((documento, reverse(documento.destino)))
    return render(request, 'accounting/capturar_documentos.html', {
        'seccion_activa': 'contabilidad', 'filas': filas, 'grupos': grupos,
        'grupo': grupo, 'consulta': consulta,
    })


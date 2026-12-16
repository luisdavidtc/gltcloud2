"""
Roles y privilegios — catálogo y resolución de permisos.

Cómo funciona
-------------
* El catálogo `MODULOS` lista, por módulo del ERP, los privilegios que el
  Dueño puede activar o desactivar para cada rol. Cada privilegio declara:
    - `codigo`   identificador estable (ej. 'ventas.crear'),
    - `roles`    roles (además de 'admin') que lo tienen **por defecto**,
                 copiados de las reglas que ya existían en el código
                 (ROLES_VENTAS, ROLES_CAJA, ...): mientras el Dueño no
                 cambie nada, el ERP se comporta exactamente como antes,
    - `urls`     nombres de URL (con namespace) que protege. El
                 `PrivilegiosMiddleware` usa este mapa: una URL mapeada
                 exige el privilegio; una URL no mapeada conserva solo sus
                 decoradores de siempre.
* Los cambios del Dueño se guardan en `PrivilegioRol` únicamente cuando
  difieren del valor por defecto.
* El Dueño (usuario admin con `es_dueno=True`) y el Superadministrador de
  la plataforma tienen siempre acceso total; no se pueden restringir.
* Solo el Dueño puede abrir y guardar la pantalla Roles y privilegios.
"""

from collections import OrderedDict

# Roles que el Dueño puede configurar (el Dueño en sí no es editable).
ROLES_CONFIGURABLES = (
    ('admin', 'Administrador'),
    ('gerente', 'Gerente'),
    ('vendedor', 'Vendedor'),
    ('tecnico', 'Técnico'),
    ('compras', 'Compras'),
    ('cajero', 'Cajero'),
    ('inventario', 'Inventario'),
    ('contador', 'Contador'),
)
CODIGOS_ROLES = tuple(r for r, _ in ROLES_CONFIGURABLES)
TODOS = CODIGOS_ROLES  # alias legible para "todos los roles"


def _p(codigo, etiqueta, roles=(), urls=()):
    return {'codigo': codigo, 'etiqueta': etiqueta, 'roles': tuple(roles), 'urls': tuple(urls)}


def _reportes():
    """Genera los privilegios de reportes a partir de los nombres de URL
    (cada reporte tiene variantes _excel/_pdf/_ticket)."""
    def con_variantes(base, extras=(), ticket=False):
        nombres = [base, f'{base}_excel', f'{base}_pdf', *extras]
        if ticket:
            nombres.append(f'{base}_ticket')
        return tuple(f'reports:{n}' for n in nombres)
    return [
        _p('reportes.ver', 'Ver el panel de reportes', urls=('reports:index', 'reports:dashboard')),
        _p('reportes.ventas', 'Reportes de ventas', urls=(
            *con_variantes('ventas_dia', ticket=True), *con_variantes('ventas_rango'), *con_variantes('top_productos'))),
        _p('reportes.inventario', 'Reporte de inventario', urls=con_variantes('inventario')),
        _p('reportes.clientes', 'Reportes de clientes', urls=con_variantes('clientes', ('cliente_historial',))),
        _p('reportes.proveedores', 'Reporte de proveedores', urls=con_variantes('proveedores')),
        _p('reportes.caja', 'Reportes de caja', urls=con_variantes('caja', ticket=True)),
        _p('reportes.gastos', 'Reporte de gastos', urls=con_variantes('gastos')),
        _p('reportes.reparaciones', 'Reporte de reparaciones', urls=con_variantes('reparaciones')),
    ]


MODULOS = [
    {'clave': 'ventas', 'nombre': 'Ventas y POS', 'icono': 'bi-shop', 'permisos': [
        _p('ventas.ver', 'Ver ventas e historial', ('vendedor',),
           ('sales:sale_list', 'sales:sale_detail', 'sales:sale_print', 'sales:sale_historial', 'sales:client_search', 'sales:product_search')),
        _p('ventas.documentos', 'Descargar PDF, enviar por correo y compartir por WhatsApp', ('vendedor',),
           ('sales:sale_pdf', 'sales:sale_email', 'sales:sale_whatsapp', 'sales:envio_reintentar')),
        _p('ventas.cambiar_pago', 'Cambiar la forma de pago de una venta', ('gerente',), ('sales:sale_cambiar_pago',)),
        _p('ventas.crear', 'Crear ventas en el POS', ('vendedor',), ('sales:sale_create', 'sales:validar_cupon_pos', 'sales:comando_pos')),
        _p('ventas.anular', 'Anular ventas', ('vendedor',), ('sales:sale_void',)),
    ]},
    {'clave': 'cotizaciones', 'nombre': 'Cotizaciones', 'icono': 'bi-file-earmark-text', 'permisos': [
        _p('cotizaciones.ver', 'Ver cotizaciones', ('vendedor',),
           ('cotizaciones:listado', 'cotizaciones:detalle', 'cotizaciones:pdf', 'cotizaciones:productos')),
        _p('cotizaciones.crear', 'Crear cotizaciones', ('vendedor',),
           ('cotizaciones:crear', 'cotizaciones:pos_guardar', 'cotizaciones:pos_cliente')),
        _p('cotizaciones.editar', 'Editar y cambiar estado', ('vendedor',),
           ('cotizaciones:editar', 'cotizaciones:estado')),
        _p('cotizaciones.convertir', 'Convertir en venta', ('vendedor',), ('cotizaciones:convertir',)),
        _p('cotizaciones.enviar', 'Enviar al cliente', ('vendedor',), ('cotizaciones:enviar',)),
    ]},
    {'clave': 'caja', 'nombre': 'Caja', 'icono': 'bi-cash-coin', 'permisos': [
        _p('caja.abrir', 'Abrir caja y ver su estado', ('vendedor', 'cajero'),
           ('cashregister:cash_status', 'cashregister:cash_open')),
        _p('caja.ver', 'Ver sesión de caja y movimientos', ('vendedor', 'cajero'),
           ('cashregister:session_detail', 'cashregister:movement_list', 'cashregister:arqueos',
            'cashregister:parcial', 'cashregister:parcial_ticket')),
        _p('caja.movimientos', 'Registrar movimientos de caja', ('vendedor', 'cajero'),
           ('cashregister:movement_create',)),
        _p('caja.cerrar', 'Cerrar caja e imprimir cierre', ('vendedor', 'cajero'),
           ('cashregister:session_close', 'cashregister:session_close_pdf', 'cashregister:session_close_ticket')),
    ]},
    {'clave': 'inventario', 'nombre': 'Inventario', 'icono': 'bi-box-seam', 'permisos': [
        _p('inventario.ver', 'Ver productos', ('inventario', 'gerente'), ('inventory:product_list',)),
        _p('inventario.crear', 'Crear e importar productos', ('inventario',),
           ('inventory:product_create', 'inventory:product_import', 'inventory:product_import_template')),
        _p('inventario.editar', 'Editar y activar/desactivar productos', ('inventario',),
           ('inventory:product_update', 'inventory:product_toggle_activo')),
        _p('inventario.eliminar', 'Eliminar productos', (), ('inventory:product_delete',)),
        _p('inventario.categorias', 'Gestionar categorías', ('inventario',),
           ('inventory:category_list', 'inventory:category_create', 'inventory:category_update',
            'inventory:category_delete')),
        _p('inventario.traslados_ver', 'Ver traslados entre sucursales', ('inventario', 'compras', 'gerente'),
           ('inventory:traslado_list',)),
        _p('inventario.traslados_enviar', 'Enviar y cancelar traslados', ('inventario',),
           ('inventory:traslado_create', 'inventory:traslado_cancelar', 'inventory:lote_cancelar')),
        _p('inventario.traslados_recibir', 'Recibir o rechazar traslados', ('inventario', 'compras', 'gerente'),
           ('inventory:traslado_confirmar', 'inventory:traslado_rechazar',
            'inventory:lote_confirmar', 'inventory:lote_rechazar')),
        _p('inventario.ajustes_ver', 'Ver ajustes y movimientos de inventario', ('inventario', 'gerente'),
           ('inventory:ajuste_list', 'inventory:ajuste_detail', 'inventory:movimiento_list')),
        _p('inventario.kardex_ver', 'Ver y exportar el Kardex de inventario', ('inventario', 'gerente', 'contador'),
           ('inventory:kardex', 'inventory:kardex_producto_search', 'inventory:kardex_exportar')),
        _p('inventario.kardex_conciliar', 'Conciliar el Kardex con el inventario real', ('inventario',),
           ('inventory:kardex_conciliar',)),
        _p('inventario.ajustes_crear', 'Registrar ajustes de inventario', ('inventario',),
           ('inventory:ajuste_create', 'inventory:ajuste_producto_search')),
        _p('inventario.bodegas_ver', 'Ver bodegas, existencias por bodega y traslados', ('inventario', 'gerente'),
           ('inventory:bodega_list', 'inventory:bodega_detail', 'inventory:existencia_list',
            'inventory:traslado_bodega_list')),
        _p('inventario.bodegas_gestionar', 'Administrar bodegas y trasladar existencias', ('inventario',),
           ('inventory:bodega_create', 'inventory:bodega_edit', 'inventory:bodega_principal',
            'inventory:bodega_toggle', 'inventory:bodega_asignar', 'inventory:bodega_quitar',
            'inventory:bodega_trasladar')),
        _p('inventario.conteo_ver', 'Ver conteos físicos', (),
           ('inventory:conteo_list', 'inventory:conteo_historial', 'inventory:conteo_detail', 'inventory:conteo_pdf')),
        _p('inventario.conteo_gestionar', 'Realizar y aprobar conteos físicos', (),
           ('inventory:conteo_iniciar', 'inventory:conteo_guardar', 'inventory:conteo_recontar',
            'inventory:conteo_aprobar', 'inventory:conteo_cancelar')),
    ]},
    {'clave': 'compras', 'nombre': 'Compras', 'icono': 'bi-cart-plus', 'permisos': [
        _p('compras.ver', 'Ver historial de compras', ('compras',),
           ('purchases:purchase_list', 'purchases:purchase_detail', 'purchases:purchase_pdf', 'purchases:gestion',
            'purchases:adjunto', 'purchases:activos', 'purchases:provider_search',
            'purchases:product_search')),
        _p('compras.crear', 'Registrar compras', ('compras',), ('purchases:purchase_create',)),
        _p('compras.editar', 'Editar y anular borradores', ('compras',),
           ('purchases:purchase_edit', 'purchases:purchase_borrador_anular', 'purchases:abono')),
        _p('compras.ordenes_ver', 'Ver y imprimir órdenes de compra', ('compras',),
           ('purchases:orden_list', 'purchases:orden_detail', 'purchases:orden_print')),
        _p('compras.ordenes_crear', 'Crear, editar y enviar a aprobación órdenes de compra', ('compras',),
           ('purchases:orden_create', 'purchases:orden_edit', 'purchases:orden_enviar')),
        _p('compras.ordenes_aprobar', 'Aprobar y cancelar órdenes de compra', ('compras',),
           ('purchases:orden_aprobar', 'purchases:orden_cancelar')),
        _p('compras.recepciones_ver', 'Ver e imprimir recepciones de mercancía', ('compras', 'inventario'),
           ('purchases:recepcion_list', 'purchases:recepcion_detail', 'purchases:recepcion_print')),
        _p('compras.recepciones_crear', 'Registrar y editar recepciones de mercancía', ('compras', 'inventario'),
           ('purchases:recepcion_create', 'purchases:recepcion_edit', 'purchases:recepcion_anular')),
        _p('compras.recepciones_confirmar', 'Confirmar recepciones (suma al inventario)', ('compras', 'inventario'),
           ('purchases:recepcion_confirmar',)),
        _p('compras.facturar', 'Generar facturas de compra desde una recepción', ('compras',),
           ('purchases:recepcion_facturar',)),
    ]},
    {'clave': 'clientes', 'nombre': 'Clientes', 'icono': 'bi-people', 'permisos': [
        _p('clientes.ver', 'Ver clientes', TODOS, ('clients:client_list', 'clients:client_modal_list')),
        _p('clientes.crear', 'Crear clientes', ('vendedor',), ('clients:client_create', 'clients:client_create_ajax')),
        _p('clientes.editar', 'Editar clientes', ('vendedor',), ('clients:client_update', 'clients:client_update_ajax')),
        _p('clientes.eliminar', 'Eliminar clientes', ('vendedor',), ('clients:client_delete',)),
    ]},
    {'clave': 'proveedores', 'nombre': 'Proveedores', 'icono': 'bi-truck', 'permisos': [
        _p('proveedores.ver', 'Ver y exportar proveedores', ('vendedor', 'compras'),
           ('providers:provider_list', 'providers:provider_detail', 'providers:provider_export_excel')),
        _p('proveedores.crear', 'Crear proveedores', ('vendedor', 'compras'),
           ('providers:provider_create', 'providers:provider_create_ajax')),
        _p('proveedores.editar', 'Editar proveedores', ('vendedor', 'compras'),
           ('providers:provider_update', 'providers:provider_toggle_estado')),
        _p('proveedores.eliminar', 'Eliminar proveedores', ('vendedor', 'compras'), ('providers:provider_delete',)),
    ]},
    {'clave': 'servicio', 'nombre': 'Servicio técnico', 'icono': 'bi-tools', 'permisos': [
        _p('servicio.ver', 'Ver órdenes de servicio', ('tecnico',),
           ('repairs:order_list', 'repairs:order_detail', 'repairs:order_print')),
        _p('servicio.crear', 'Crear órdenes', ('tecnico',), ('repairs:order_create',)),
        _p('servicio.actualizar', 'Cambiar estado y subir evidencias', ('tecnico',),
           ('repairs:order_update_status', 'repairs:evidence_upload')),
        _p('servicio.facturar', 'Facturar órdenes', ('tecnico',), ('repairs:order_invoice',)),
    ]},
    {'clave': 'gastronomia', 'nombre': 'Restaurantes y Gastronomía', 'icono': 'bi-cup-hot', 'permisos': [
        _p('gastronomia.panel', 'Consultar el panel gastronómico', ('gerente', 'cajero', 'vendedor', 'mesero'),
           ('gastronomia:panel',)),
        _p('gastronomia.configurar', 'Configurar modalidades de atención', ('gerente',),
           ('gastronomia:configuracion',)),
        _p('gastronomia.lotes', 'Registrar lotes y consultar vencimientos', ('gerente', 'inventario'),
           ('gastronomia:lotes', 'gastronomia:lote_nuevo', 'gastronomia:lote_editar')),
        _p('gastronomia.recetas', 'Consultar costos y gestionar recetas e insumos', ('gerente', 'inventario'),
           ('gastronomia:recetas', 'gastronomia:receta_nueva', 'gastronomia:receta_version',
            'gastronomia:receta_detalle', 'gastronomia:insumo')),
    ]},
    {'clave': 'tienda', 'nombre': 'Tienda online', 'icono': 'bi-shop-window', 'permisos': [
        _p('tienda.panel', 'Ver resumen, catálogo y pedidos', ('vendedor', 'gerente'),
           ('tienda:resumen', 'tienda:catalogo', 'tienda:catalogo_visibilidad', 'tienda:producto_fotos',
            'tienda:producto_foto_eliminar', 'tienda:pedidos', 'tienda:pedido_detalle', 'tienda:pedido_estado',
            'tienda:guia_nueva', 'tienda:guia_interna', 'tienda:guia_editar', 'tienda:guia_imprimir', 'tienda:guia_imprimir_individual',
            'tienda:guia_adjunto')),
        _p('tienda.facturar', 'Facturar pedidos online', ('vendedor',), ('tienda:pedido_facturar',)),
        _p('tienda.ajustes', 'Diseño, banners, pagos y configuración', (),
           ('tienda:pagos', 'tienda:diseno', 'tienda:diseno_restaurar', 'tienda:diseno_previa',
            'tienda:banner_nuevo', 'tienda:banner_editar', 'tienda:banner_eliminar',
            'tienda:destacar_producto', 'tienda:configuracion')),
    ]},
    {'clave': 'contabilidad', 'nombre': 'Contabilidad', 'icono': 'bi-calculator', 'permisos': [
        _p('contabilidad.ver', 'Entrar a Contabilidad', ('contador',), ('accounting:dashboard', 'accounting:plan_cuentas', 'accounting:plan_cuentas_crear', 'accounting:plan_cuentas_editar', 'accounting:plan_cuentas_desactivar', 'accounting:plan_cuentas_eliminar', 'accounting:plan_cuentas_sembrar', 'accounting:configuracion', 'accounting:perfiles_inventario', 'accounting:periodo_crear', 'accounting:periodo_cerrar', 'accounting:periodo_reabrir', 'accounting:impuesto_crear', 'accounting:impuesto_editar', 'accounting:bancos', 'accounting:bancos_traslado', 'accounting:asientos_list', 'accounting:asientos_crear', 'accounting:asientos_detail', 'accounting:asientos_contabilizar', 'accounting:asientos_anular', 'accounting:comprobantes_list', 'accounting:comprobantes_crear', 'accounting:comprobantes_detail', 'accounting:comprobantes_anular', 'accounting:conciliacion_list', 'accounting:conciliacion_crear', 'accounting:conciliacion_detail', 'accounting:conciliacion_agregar_linea', 'accounting:conciliacion_auto', 'accounting:conciliacion_cerrar', 'accounting:conciliacion_linea', 'accounting:conciliacion_desconciliar', 'accounting:diario_general', 'accounting:libro_mayor', 'accounting:libro_mayor_cuenta', 'accounting:balance_prueba', 'accounting:balance_general', 'accounting:estado_resultados', 'accounting:cuentas_por_cobrar', 'accounting:cuentas_por_pagar', 'accounting:capturar_documentos', 'accounting:en_desarrollo')),
    ]},
    {'clave': 'municipal', 'nombre': 'Gestión Municipal (demostración)', 'icono': 'bi-bank2', 'permisos': [
        _p('municipal.ver', 'Ver las pantallas de Gestión Municipal', ('gerente', 'contador'),
           ('municipal:inicio', 'municipal:modulo', 'municipal:seccion')),
    ]},
    {'clave': 'creditos', 'nombre': 'Créditos (cartera)', 'icono': 'bi-credit-card', 'permisos': [
        _p('creditos.ver', 'Ver créditos, cuotas, pagos, mora e historial', ('vendedor',),
           ('creditos:credito_list', 'creditos:credito_detail', 'creditos:cuota_list', 'creditos:pago_list',
            'creditos:mora_list', 'creditos:historial_list', 'creditos:credito_historial')),
        _p('creditos.registrar', 'Registrar créditos y definir su plan de cuotas', ('vendedor',),
           ('creditos:credito_registrar', 'creditos:credito_plan')),
        _p('creditos.abonar', 'Registrar abonos y pagos de cuotas, y liquidar mora', ('vendedor',),
           ('creditos:credito_abonar', 'creditos:mora_liquidar')),
        _p('creditos.reportes', 'Ver reportes de cartera y estados de cuenta', ('vendedor',),
           ('creditos:cartera', 'creditos:cartera_excel', 'creditos:cartera_pdf', 'creditos:estado_cuenta',
            'creditos:estado_cuenta_excel', 'creditos:estado_cuenta_pdf', 'creditos:estado_cuenta_cliente')),
    ]},
    {'clave': 'ingresos', 'nombre': 'Ingresos (cobros a clientes)', 'icono': 'bi-box-arrow-in-down', 'permisos': [
        _p('ingresos.ver', 'Ver historial de ingresos, estados de cuenta y saldos a favor',
           ('vendedor', 'cajero', 'gerente', 'contador'),
           ('ingresos_egresos:ingreso_list', 'ingresos_egresos:ingreso_detail', 'ingresos_egresos:cliente_buscar',
            'ingresos_egresos:cliente_info', 'ingresos_egresos:estado_cuenta_index', 'ingresos_egresos:estado_cuenta')),
        _p('ingresos.crear', 'Registrar ingresos de clientes', ('vendedor', 'cajero'),
           ('ingresos_egresos:ingreso_create',)),
        _p('ingresos.saldo_usar', 'Aplicar el saldo a favor de un cliente a sus deudas', ('vendedor', 'cajero'),
           ('ingresos_egresos:saldo_usar',)),
        _p('ingresos.anular', 'Anular ingresos y revertir aplicaciones de saldo a favor', (),
           ('ingresos_egresos:ingreso_anular', 'ingresos_egresos:saldo_uso_revertir')),
    ]},
    {'clave': 'egresos', 'nombre': 'Egresos (gastos)', 'icono': 'bi-box-arrow-up', 'permisos': [
        _p('egresos.ver', 'Ver historial y detalle de gastos', ('vendedor', 'cajero', 'gerente', 'contador'),
           ('ingresos_egresos:gasto_list', 'ingresos_egresos:gasto_detail')),
        _p('egresos.crear', 'Registrar gastos', ('vendedor', 'cajero'), ('ingresos_egresos:gasto_create', 'ingresos_egresos:categoria_crear',
            'ingresos_egresos:proveedor_buscar')),
        _p('egresos.anular', 'Anular gastos', (), ('ingresos_egresos:gasto_anular',)),
    ]},
    {'clave': 'nomina', 'nombre': 'Nómina electrónica', 'icono': 'bi-people-fill', 'permisos': [
        _p('nomina.ver', 'Ver dashboard, empleados, anticipos, períodos y liquidaciones',
           ('gerente', 'contador'),
           ('nomina:dashboard', 'nomina:empleado_list', 'nomina:empleado_detail', 'nomina:empleado_buscar',
            'nomina:anticipo_list', 'nomina:novedad_list', 'nomina:periodo_list', 'nomina:periodo_detail',
            'nomina:liquidacion_detail', 'nomina:liquidacion_pdf', 'nomina:periodo_pdfs_zip', 'nomina:reportes')),
        _p('nomina.empleados', 'Crear y editar empleados y contratos', ('gerente',),
           ('nomina:empleado_create', 'nomina:empleado_edit', 'nomina:contrato_create', 'nomina:novedad_create')),
        _p('nomina.liquidar', 'Crear períodos, calcular y pagar liquidaciones', ('contador',),
           ('nomina:periodo_create', 'nomina:periodo_liquidar', 'nomina:liquidacion_pagar')),
    ]},
    {'clave': 'reportes', 'nombre': 'Reportes', 'icono': 'bi-graph-up', 'permisos': _reportes()},
    {'clave': 'usuarios', 'nombre': 'Usuarios', 'icono': 'bi-person-gear', 'permisos': [
        _p('usuarios.ver', 'Ver usuarios', (), ('accounts:user_list',)),
        _p('usuarios.crear', 'Crear usuarios', (), ('accounts:user_create',)),
        _p('usuarios.editar', 'Editar usuarios', (), ('accounts:user_update',)),
        _p('usuarios.eliminar', 'Eliminar usuarios', (), ('accounts:user_delete',)),
    ]},
    {'clave': 'configuracion', 'nombre': 'Configuración', 'icono': 'bi-building-gear', 'permisos': [
        _p('saas.pagos', 'Registrar pagos de la suscripción', (), ('tenants:saas_pagos',)),
        _p('saas.variables', 'Configurar la alerta de licencia SaaS', (), ('tenants:saas_variables',)),
        _p('saas.api', 'Administrar credenciales de API de la empresa', (), ('tenants:saas_api',)),
        _p('saas.exportar', 'Exportar el catálogo de la empresa', (), ('tenants:saas_exportaciones', 'tenants:saas_exportar_catalogo')),
        _p('saas.licencia', 'Consultar la licencia SaaS', (), ('tenants:saas_licencia',)),
        _p('saas.plan', 'Consultar el plan SaaS', (), ('tenants:saas_plan',)),
        _p('saas.solicitar', 'Solicitar servicios SaaS', ()),
        _p('configuracion.empresa', 'Configuración de la empresa', (), ('company:config', 'inventory:configuracion')),
        _p('configuracion.migraciones', 'Importar datos y saldos iniciales', (),
           ('company:migraciones', 'company:migracion_plantilla', 'company:migracion_detalle', 'company:migracion_fila')),
        _p('configuracion.sucursales', 'Sucursales', (), ('company:sucursales',)),
        _p('configuracion.metodos_pago', 'Métodos de pago', (),
           ('company:payment_method_create', 'company:payment_method_edit', 'company:payment_method_toggle',
            'company:payment_method_delete', 'company:payment_method_reorder',
            'company:metodo_pago_movimientos', 'company:metodo_pago_movimiento_crear',
            'company:metodo_pago_sincronizar_cierres')),
    ]},
    {'clave': 'seguridad', 'nombre': 'Seguridad', 'icono': 'bi-shield-lock', 'permisos': [
        _p('seguridad.gestionar', 'Configuración, historial, tokens y auditoría', (),
           ('security:config', 'security:historial', 'security:tokens_emitidos', 'security:auditoria')),
    ]},
]

# ---------------------------------------------------------------- índices

PERMISOS = OrderedDict()   # codigo -> dict del privilegio (+ 'modulo')
URL_A_PERMISO = {}         # nombre de URL con namespace -> codigo

for _modulo in MODULOS:
    for _perm in _modulo['permisos']:
        PERMISOS[_perm['codigo']] = dict(_perm, modulo=_modulo['clave'])
        for _url in _perm['urls']:
            URL_A_PERMISO[_url] = _perm['codigo']


def restriccion_rol(rol, codigo):
    if codigo in {'ingresos.anular', 'egresos.anular'}:
        return 'Solo el dueño'
    if rol == 'vendedor' and codigo.startswith('compras.'):
        return 'Reservado a roles de compras'
    return ''


# Los buscadores también forman parte de flujos de registro independientes
# del permiso para consultar el historial.
PERMISOS_AUXILIARES = {
    'sales:client_search': ('ventas.crear',),
    'sales:product_search': ('ventas.crear',),
    'validar_pin_eliminacion': ('ventas.crear',),
    'purchases:product_search': (
        'compras.crear', 'compras.editar', 'compras.ordenes_crear', 'compras.recepciones_crear',
    ),
    'purchases:provider_search': ('compras.crear', 'compras.editar'),
    'ingresos_egresos:cliente_buscar': ('ingresos.crear',),
    'ingresos_egresos:cliente_info': ('ingresos.crear',),
}


def valor_por_defecto(rol, codigo):
    """True si `rol` tiene `codigo` mientras el Dueño no lo haya cambiado."""
    perm = PERMISOS.get(codigo)
    if perm is None or restriccion_rol(rol, codigo):
        return False
    return rol == 'admin' or rol in perm['roles']


# ------------------------------------------------------------ resolución

def es_dueno(request):
    """Dueño efectivo en la empresa activa: Superadministrador, o usuario
    marcado como dueño que además opera con rol de administrador."""
    usuario = getattr(request, 'user', None)
    if usuario is None or not usuario.is_authenticated:
        return False
    if usuario.is_superuser:
        return True
    return bool(usuario.es_dueno and getattr(request, 'rol_en_empresa', None) == 'admin')


def etiqueta_rol(request_o_usuario, rol=None):
    """Nombre visible del rol (muestra 'Dueño' para el dueño)."""
    usuario = getattr(request_o_usuario, 'user', request_o_usuario)
    if usuario.es_dueno and (rol or usuario.role) == 'admin':
        return 'Dueño'
    return dict(ROLES_CONFIGURABLES).get(rol or usuario.role, usuario.get_role_display())


def permisos_del_rol(empresa, rol):
    """Conjunto de códigos concedidos a `rol` en `empresa` (defaults +
    cambios guardados por el Dueño)."""
    from .models import PrivilegioRol
    concedidos = {c for c in PERMISOS if valor_por_defecto(rol, c)}
    if empresa is None:
        return concedidos
    empresas = [empresa.pk]
    if empresa.empresa_principal_id and empresa.empresa_principal_id != empresa.pk:
        empresas.insert(0, empresa.empresa_principal_id)
    filas = PrivilegioRol.objects.filter(empresa_id__in=empresas, rol=rol).values_list(
        'empresa_id', 'codigo', 'permitido',
    )
    por_empresa = {pk: {} for pk in empresas}
    for empresa_id, codigo, permitido in filas:
        por_empresa[empresa_id][codigo] = permitido
    for empresa_id in empresas:
        for codigo, permitido in por_empresa[empresa_id].items():
            if codigo in PERMISOS and not restriccion_rol(rol, codigo):
                (concedidos.add if permitido else concedidos.discard)(codigo)
    return concedidos


def permisos_de_request(request):
    """Códigos concedidos al usuario de este request (cacheado)."""
    cache = getattr(request, '_privilegios_cache', None)
    if cache is not None:
        return cache
    if es_dueno(request):
        cache = set(PERMISOS)
    else:
        rol = getattr(request, 'rol_en_empresa', None)
        cache = permisos_del_rol(getattr(request, 'empresa', None), rol) if rol else set()
    request._privilegios_cache = cache
    return cache


def tiene_permiso(request, codigo):
    usuario = getattr(request, 'user', None)
    if usuario is None or not usuario.is_authenticated:
        return False
    if usuario.is_superuser:
        return True
    return codigo in permisos_de_request(request)

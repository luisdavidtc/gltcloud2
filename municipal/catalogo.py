"""
Catálogo de Gestión Municipal (GLT Cloud Municipal) — FASE 1: SOLO ESTRUCTURA.

Todo lo que se ve en las pantallas municipales sale de este archivo: módulos,
submódulos, columnas de cada tabla y muestras de texto para los datos ficticios.
No hay modelos ni lógica de negocio. Cuando un submódulo se implemente de
verdad, se le da su propia vista/URL (o se alimenta `generar_filas` desde el
backend) y se marca `real=True` aquí para quitarle el aviso de demostración.

Python puro (sin importar Django) para poder probarlo de forma aislada.
"""

# ------------------------------------------------------------ constructores

def cod(p):
    return ('Código', 'cod', p)


def txt(etiqueta, muestras=()):
    return (etiqueta, 'txt', list(muestras))


def sel(etiqueta, opciones):
    return (etiqueta, 'sel', list(opciones))


def fecha(etiqueta='Fecha'):
    return (etiqueta, 'fecha', None)


def monto(etiqueta='Monto'):
    return (etiqueta, 'monto', None)


def num(etiqueta):
    return (etiqueta, 'num', None)


def pct(etiqueta):
    return (etiqueta, 'pct', None)


def est(*opciones):
    return ('Estado', 'estado', list(opciones))


def S(slug, titulo, descripcion, cols, icono='bi-table', **extra):
    """Submódulo de tipo tabla (por defecto)."""
    return dict(slug=slug, titulo=titulo, descripcion=descripcion, columnas=cols,
                icono=icono, tipo='tabla', real=False, **extra)


def FORM(slug, titulo, descripcion, campos, icono='bi-ui-checks-grid', **extra):
    """Submódulo de tipo formulario de configuración. campos = [(etiqueta, tipo, valor|opciones)]."""
    return dict(slug=slug, titulo=titulo, descripcion=descripcion, campos=campos,
                icono=icono, tipo='formulario', real=False, columnas=[], **extra)


def REPORTES(prefijo, nombres, descripcion):
    """Submódulo 'Reportes ...': lista de reportes PLANIFICADOS (no existen todavía)."""
    return S('reportes', 'Reportes', descripcion, [
        cod(prefijo), txt('Reporte', nombres),
        sel('Periodicidad', ['Mensual', 'Trimestral', 'Anual']),
        sel('Formato previsto', ['PDF', 'Excel', 'PDF y Excel']),
        est('Planificado'),
    ], icono='bi-file-earmark-bar-graph')


def M(slug, titulo, icono, descripcion, secciones, nota=''):
    return dict(slug=slug, titulo=titulo, icono=icono, descripcion=descripcion,
                secciones=secciones, nota=nota)


# ------------------------------------------------------------ muestras comunes

DEPENDENCIAS = ['Despacho del Alcalde', 'Administración y Finanzas', 'Hacienda Municipal',
                'Obras y Servicios Públicos', 'Catastro', 'Recursos Humanos',
                'Atención al Ciudadano', 'Consultoría Jurídica']
PARROQUIAS = ['Parroquia Centro', 'Parroquia Norte', 'Parroquia Sur', 'Parroquia Oriente']
PERSONAS = ['Ana Pérez', 'Luis Rodríguez', 'Carmen Silva', 'José Martínez', 'Rosa Gómez', 'Pedro Díaz']
BANCOS = ['Banco A (demo)', 'Banco B (demo)', 'Banco C (demo)']
PRIORIDAD = ['Alta', 'Media', 'Baja']

# ------------------------------------------------------------ módulos

MODULOS = [

    M('panel', 'Panel municipal', 'bi-speedometer2',
      'Vista general de la gestión: finanzas, recaudación, presupuesto, actividad y pendientes.', [
        dict(slug='dashboard-general', titulo='Dashboard general', icono='bi-speedometer2',
             descripcion='Resumen ejecutivo de la alcaldía con indicadores de muestra.',
             tipo='dashboard', real=False, columnas=[]),
        S('indicadores-financieros', 'Indicadores financieros', 'Razones e indicadores clave de la salud financiera municipal.', [
            cod('IND'), txt('Indicador', ['Autonomía financiera', 'Liquidez corriente', 'Gasto de personal / ingresos', 'Inversión / gasto total']),
            monto('Valor actual'), pct('Variación'), est('Favorable', 'En observación', 'Desfavorable')], 'bi-graph-up-arrow'),
        S('resumen-recaudacion', 'Resumen de recaudación', 'Meta frente a lo recaudado por tributo.', [
            cod('REC'), sel('Tributo', ['Inmuebles urbanos', 'Actividad económica', 'Propaganda comercial', 'Vehículos', 'Tasas administrativas']),
            monto('Meta anual'), monto('Recaudado'), pct('Cumplimiento'), est('En rango', 'Alerta')], 'bi-cash-coin'),
        S('estado-presupuestario', 'Estado presupuestario', 'Asignado, comprometido y ejecutado por partida.', [
            txt('Partida', ['Personal', 'Bienes y servicios', 'Transferencias', 'Obras públicas', 'Servicios básicos']),
            monto('Asignado'), monto('Comprometido'), pct('Ejecución'), est('En rango', 'Alerta', 'Sobre ejecución')], 'bi-pie-chart'),
        S('actividad-reciente', 'Actividad reciente', 'Últimas acciones registradas por los funcionarios (muestra).', [
            fecha('Fecha'), sel('Módulo', ['Tributos', 'Tesorería', 'Compras', 'Obras', 'Catastro']),
            txt('Actividad', ['Registro de contribuyente', 'Orden de pago preparada', 'Solicitud de compra creada', 'Avance de obra cargado']),
            txt('Funcionario', PERSONAS), est('Completado', 'En proceso')], 'bi-clock-history'),
        S('alertas-tareas', 'Alertas y tareas pendientes', 'Avisos que requieren atención de los funcionarios.', [
            cod('TAR'), txt('Descripción', ['Revisar conciliación del mes', 'Aprobar modificación presupuestaria', 'Atender reclamos vencidos', 'Cargar avance de obra']),
            sel('Prioridad', PRIORIDAD), fecha('Vence'), est('Pendiente', 'En proceso', 'Vencido')], 'bi-bell'),
    ]),

    M('presupuesto', 'Presupuesto público', 'bi-piggy-bank',
      'Formulación, modificación y seguimiento del presupuesto anual de la alcaldía.', [
        S('presupuesto-anual', 'Presupuesto anual', 'Presupuestos por ejercicio fiscal.', [
            cod('PRE'), sel('Ejercicio', ['2026', '2025']), txt('Descripción', ['Presupuesto de ingresos y gastos', 'Presupuesto de inversión', 'Reformulación semestral']),
            monto('Total'), fecha('Aprobación'), est('Aprobado', 'En revisión', 'Borrador')], 'bi-calendar2-range'),
        S('ingresos-presupuestados', 'Ingresos presupuestados', 'Estimación de ingresos propios y transferencias.', [
            cod('ING'), txt('Rubro', ['Impuesto sobre inmuebles urbanos', 'Actividad económica', 'Tasas administrativas', 'Situado constitucional', 'Transferencias nacionales']),
            sel('Tipo', ['Ingreso propio', 'Transferencia']), monto('Monto estimado'), pct('Peso'), est('Vigente', 'En revisión')], 'bi-box-arrow-in-down'),
        S('gastos-presupuestados', 'Gastos presupuestados', 'Asignaciones de gasto por partida y dependencia.', [
            cod('GAS'), txt('Partida', ['Sueldos y salarios', 'Mantenimiento vial', 'Materiales de oficina', 'Servicios básicos', 'Equipos']),
            sel('Categoría', ['Personal', 'Bienes y servicios', 'Inversión']), sel('Dependencia', DEPENDENCIAS), monto('Asignado'), est('Vigente', 'En revisión')], 'bi-box-arrow-up'),
        S('modificaciones', 'Modificaciones presupuestarias', 'Traspasos, créditos adicionales y rectificaciones.', [
            cod('MOD'), sel('Tipo', ['Traspaso', 'Crédito adicional', 'Rectificación']), txt('Motivo', ['Refuerzo de partida de obras', 'Ajuste por nuevos ingresos', 'Corrección de asignación']),
            monto('Monto'), fecha('Fecha'), est('Aprobada', 'En revisión', 'Rechazada')], 'bi-arrow-left-right'),
        S('ejecucion', 'Ejecución presupuestaria', 'Comparación de lo presupuestado con lo comprometido y pagado.', [
            txt('Partida', ['Personal', 'Obras públicas', 'Servicios básicos', 'Bienes y servicios']),
            monto('Presupuestado'), monto('Comprometido'), monto('Pagado'), pct('Avance'), est('En rango', 'Alerta')], 'bi-bar-chart-steps'),
        REPORTES('PRP', ['Ejecución por partida', 'Modificaciones del período', 'Ingresos vs. gastos'], 'Reportes presupuestarios previstos.'),
    ]),

    M('contabilidad', 'Contabilidad gubernamental', 'bi-journal-bookmark',
      'Registro contable del sector público: cuentas, asientos, libros y estados financieros.', [
        S('plan-cuentas', 'Plan de cuentas', 'Catálogo de cuentas contables.', [
            txt('Cuenta', ['1.1.01 Caja y bancos', '1.1.02 Cuentas por cobrar', '2.1.01 Cuentas por pagar', '3.1.01 Patrimonio', '4.1.01 Ingresos tributarios', '5.1.01 Gastos de personal']),
            sel('Tipo', ['Activo', 'Pasivo', 'Patrimonio', 'Ingreso', 'Gasto']), sel('Naturaleza', ['Deudora', 'Acreedora']), est('Activa', 'Inactiva')], 'bi-list-columns-reverse'),
        S('asientos', 'Asientos contables', 'Registro de asientos de diario.', [
            cod('ASI'), fecha('Fecha'), txt('Concepto', ['Registro de ingresos del mes', 'Pago a proveedores', 'Ajuste de cierre']), monto('Debe'), monto('Haber'), est('Contabilizado', 'Borrador')], 'bi-pencil-square'),
        S('libro-diario', 'Libro diario', 'Consulta cronológica de asientos.', [
            fecha('Fecha'), cod('ASI'), txt('Descripción', ['Ingresos por impuestos', 'Pago de nómina', 'Compra de materiales']), monto('Debe'), monto('Haber')], 'bi-book'),
        S('libro-mayor', 'Libro mayor', 'Movimientos y saldos por cuenta.', [
            txt('Cuenta', ['1.1.01 Caja y bancos', '4.1.01 Ingresos tributarios', '5.1.01 Gastos de personal']), monto('Saldo inicial'), monto('Debe'), monto('Haber'), monto('Saldo final')], 'bi-journals'),
        S('comprobantes', 'Comprobantes', 'Comprobantes de ingreso, egreso y diario.', [
            cod('CMP'), sel('Tipo', ['Ingreso', 'Egreso', 'Diario']), fecha('Fecha'), monto('Monto'), est('Contabilizado', 'Borrador', 'Anulado')], 'bi-receipt'),
        S('balance-comprobacion', 'Balance de comprobación', 'Sumas y saldos del período.', [
            txt('Cuenta', ['Caja y bancos', 'Cuentas por cobrar', 'Cuentas por pagar', 'Ingresos tributarios', 'Gastos de personal']), monto('Suma debe'), monto('Suma haber'), monto('Saldo'), est('Cerrado', 'En revisión')], 'bi-clipboard-data'),
        S('estados-financieros', 'Estados financieros', 'Estados previstos del ejercicio.', [
            cod('EEF'), txt('Estado', ['Balance general', 'Estado de resultados', 'Flujo de efectivo']), sel('Período', ['Mensual', 'Trimestral', 'Anual']), est('Planificado')], 'bi-file-earmark-spreadsheet'),
        REPORTES('RCO', ['Mayor analítico', 'Libro diario por período', 'Balance de comprobación'], 'Reportes contables previstos.'),
    ]),

    M('tesoreria', 'Tesorería', 'bi-bank',
      'Control de ingresos, egresos, cuentas y órdenes de pago.', [
        S('resumen', 'Resumen de tesorería', 'Posición de caja por cuenta.', [
            sel('Cuenta', BANCOS), monto('Saldo inicial'), monto('Ingresos'), monto('Egresos'), monto('Saldo final'), est('Conciliado', 'Pendiente')], 'bi-wallet2'),
        S('ingresos', 'Ingresos', 'Ingresos recibidos por fuente.', [
            cod('ING'), fecha('Fecha'), sel('Fuente', ['Recaudación tributaria', 'Transferencia', 'Tasas']), monto('Monto'), est('Registrado', 'En revisión')], 'bi-box-arrow-in-down'),
        S('egresos', 'Egresos', 'Pagos realizados por concepto.', [
            cod('EGR'), fecha('Fecha'), txt('Beneficiario', ['Proveedor A (demo)', 'Nómina quincenal', 'Contratista B (demo)']), monto('Monto'), est('Pagado', 'Pendiente')], 'bi-box-arrow-up'),
        S('cuentas-bancarias', 'Cuentas bancarias', 'Cuentas de la alcaldía.', [
            cod('CTB'), sel('Banco', BANCOS), sel('Tipo', ['Corriente', 'Ahorro']), txt('Finalidad', ['Operativa', 'Nómina', 'Obras']), monto('Saldo'), est('Activa', 'Inactiva')], 'bi-credit-card-2-front'),
        S('movimientos-bancarios', 'Movimientos bancarios', 'Movimientos importados o registrados.', [
            fecha('Fecha'), sel('Cuenta', BANCOS), txt('Descripción', ['Depósito', 'Transferencia emitida', 'Comisión bancaria']), monto('Monto'), est('Conciliado', 'Pendiente')], 'bi-arrow-left-right'),
        S('conciliacion', 'Conciliación bancaria', 'Conciliación por cuenta y período.', [
            cod('CON'), sel('Cuenta', BANCOS), sel('Período', ['Septiembre 2026', 'Octubre 2026']), monto('Diferencia'), est('Conciliado', 'En proceso', 'Pendiente')], 'bi-check2-square'),
        S('ordenes-pago', 'Órdenes de pago', 'Órdenes pendientes de revisión o pago.', [
            cod('OPG'), txt('Beneficiario', ['Proveedor A (demo)', 'Contratista B (demo)', 'Servicios C (demo)']), fecha('Fecha'), monto('Monto'), est('Aprobado', 'En revisión', 'Pendiente', 'Rechazado')], 'bi-file-earmark-check'),
        REPORTES('RTE', ['Flujo de caja', 'Movimientos por cuenta', 'Conciliaciones del período'], 'Reportes de tesorería previstos.'),
    ]),

    M('catastro', 'Catastro municipal', 'bi-map',
      'Registro, ubicación y valoración de los inmuebles del municipio.', [
        S('inmuebles', 'Registro de inmuebles', 'Inmuebles del municipio.', [
            cod('INM'), txt('Dirección', ['Calle 1, Sector El Centro', 'Av. Principal, Urb. Norte', 'Calle 5, Sector Sur']), sel('Parroquia', PARROQUIAS), sel('Uso', ['Residencial', 'Comercial', 'Industrial', 'Terreno']), est('Activo', 'En revisión')], 'bi-house'),
        S('propietarios', 'Propietarios y contribuyentes', 'Personas vinculadas a inmuebles.', [
            cod('CTR'), txt('Nombre', PERSONAS), sel('Tipo', ['Persona natural', 'Persona jurídica']), num('Inmuebles'), est('Activo', 'En revisión')], 'bi-people'),
        S('fichas', 'Fichas catastrales', 'Ficha técnica de cada inmueble.', [
            cod('FCH'), txt('Inmueble', ['INM-2026-0001', 'INM-2026-0002', 'INM-2026-0003']), num('Área terreno (m²)'), num('Área construcción (m²)'), fecha('Actualización'), est('Completado', 'En revisión')], 'bi-card-checklist'),
        S('ubicacion', 'Ubicación de inmuebles', 'Parroquia, sector y coordenadas.', [
            cod('UBC'), sel('Parroquia', PARROQUIAS), txt('Sector', ['El Centro', 'La Floresta', 'Los Mangos', 'Villa Nueva']), txt('Referencia', ['Frente a la plaza', 'Cerca del mercado', 'Junto al liceo']), est('Registrado', 'En revisión')], 'bi-geo-alt'),
        S('clasificacion', 'Clasificación de propiedades', 'Tipos y categorías catastrales.', [
            cod('CLA'), txt('Categoría', ['Vivienda unifamiliar', 'Local comercial', 'Galpón industrial', 'Terreno baldío']), sel('Uso', ['Residencial', 'Comercial', 'Industrial']), est('Vigente')], 'bi-diagram-2'),
        S('avaluos', 'Avalúos', 'Valoración de inmuebles.', [
            cod('AVL'), txt('Inmueble', ['INM-2026-0001', 'INM-2026-0002', 'INM-2026-0003']), fecha('Fecha'), monto('Valor estimado'), est('Aprobado', 'En revisión', 'Pendiente')], 'bi-calculator'),
        S('historial', 'Historial catastral', 'Cambios registrados en cada inmueble.', [
            fecha('Fecha'), txt('Inmueble', ['INM-2026-0001', 'INM-2026-0002']), sel('Cambio', ['Cambio de propietario', 'Ampliación', 'Reclasificación', 'Actualización de avalúo']), txt('Funcionario', PERSONAS), est('Registrado')], 'bi-clock-history'),
    ]),

    M('tributos', 'Tributos y recaudación', 'bi-cash-stack',
      'Contribuyentes, obligaciones, estados de cuenta, pagos y convenios.', [
        S('impuestos', 'Impuestos municipales', 'Catálogo de impuestos.', [
            cod('IMP'), txt('Impuesto', ['Inmuebles urbanos', 'Actividad económica', 'Vehículos', 'Propaganda comercial']), sel('Periodicidad', ['Anual', 'Trimestral', 'Mensual']), est('Vigente', 'En revisión')], 'bi-percent'),
        S('tasas', 'Tasas y contribuciones', 'Tasas por servicios y contribuciones.', [
            cod('TAS'), txt('Concepto', ['Aseo urbano', 'Permiso de construcción', 'Mercado municipal', 'Cementerio']), sel('Tipo', ['Tasa', 'Contribución']), est('Vigente', 'En revisión')], 'bi-tag'),
        S('contribuyentes', 'Registro de contribuyentes', 'Contribuyentes inscritos.', [
            cod('CTR'), txt('Nombre / Razón social', ['Ana Pérez', 'Comercial A (demo)', 'Luis Rodríguez', 'Taller B (demo)']), sel('Tipo', ['Persona natural', 'Persona jurídica']), fecha('Inscripción'), est('Activo', 'En revisión', 'Suspendido')], 'bi-person-vcard'),
        S('liquidacion', 'Liquidación de obligaciones', 'Obligaciones generadas (sin cálculo real).', [
            cod('LIQ'), txt('Contribuyente', PERSONAS), sel('Concepto', ['Inmuebles urbanos', 'Actividad económica', 'Aseo urbano']), fecha('Emisión'), monto('Monto'), est('Pendiente', 'Pagado', 'Vencido')], 'bi-calculator'),
        S('estado-cuenta', 'Estado de cuenta', 'Resumen por contribuyente.', [
            cod('CTR'), txt('Contribuyente', PERSONAS), monto('Facturado'), monto('Pagado'), monto('Saldo'), est('Al día', 'Moroso')], 'bi-file-earmark-text'),
        S('pagos', 'Pagos registrados', 'Pagos de ejemplo (no hay pagos reales).', [
            cod('PAG'), txt('Contribuyente', PERSONAS), fecha('Fecha'), sel('Método', ['Transferencia', 'Efectivo', 'Punto de venta']), monto('Monto'), est('Registrado', 'En revisión')], 'bi-credit-card'),
        S('deudas', 'Deudas pendientes', 'Deudas por contribuyente y antigüedad.', [
            cod('DEU'), txt('Contribuyente', PERSONAS), sel('Concepto', ['Inmuebles urbanos', 'Actividad económica']), fecha('Vencimiento'), monto('Monto'), est('Vencido', 'Pendiente')], 'bi-exclamation-triangle'),
        S('convenios', 'Convenios de pago', 'Acuerdos de pago en cuotas.', [
            cod('CNV'), txt('Contribuyente', PERSONAS), num('Cuotas'), monto('Monto total'), fecha('Inicio'), est('Vigente', 'En revisión', 'Incumplido')], 'bi-file-earmark-medical'),
        REPORTES('RRE', ['Recaudación por tributo', 'Deuda por antigüedad', 'Pagos del período'], 'Reportes de recaudación previstos.'),
    ]),

    M('compras', 'Compras y contrataciones', 'bi-bag-check',
      'Solicitudes, requisiciones, órdenes, proveedores, cotizaciones y contratos.', [
        S('solicitudes', 'Solicitudes de compra', 'Solicitudes de las dependencias.', [
            cod('SOL'), sel('Dependencia', DEPENDENCIAS), txt('Descripción', ['Material de oficina', 'Repuestos de vehículos', 'Equipos de cómputo']), fecha('Fecha'), est('Aprobado', 'En revisión', 'Rechazado')], 'bi-cart-plus'),
        S('requisiciones', 'Requisiciones', 'Requisiciones de bienes y servicios.', [
            cod('REQ'), sel('Dependencia', DEPENDENCIAS), num('Ítems'), monto('Monto estimado'), est('Aprobado', 'En revisión', 'Pendiente')], 'bi-card-list'),
        S('ordenes-compra', 'Órdenes de compra', 'Órdenes emitidas a proveedores.', [
            cod('OCO'), txt('Proveedor', ['Proveedor A (demo)', 'Proveedor B (demo)', 'Proveedor C (demo)']), fecha('Fecha'), monto('Monto'), est('Aprobado', 'En proceso', 'Recibido')], 'bi-file-earmark-text'),
        S('proveedores', 'Proveedores', 'Registro de proveedores.', [
            cod('PRV'), txt('Razón social', ['Proveedor A (demo)', 'Proveedor B (demo)', 'Servicios C (demo)']), sel('Rubro', ['Papelería', 'Construcción', 'Tecnología', 'Transporte']), est('Activo', 'En revisión', 'Suspendido')], 'bi-truck'),
        S('cotizaciones', 'Cotizaciones', 'Ofertas recibidas.', [
            cod('COT'), txt('Proveedor', ['Proveedor A (demo)', 'Proveedor B (demo)']), txt('Solicitud', ['SOL-2026-0001', 'SOL-2026-0002']), monto('Monto ofertado'), est('Recibido', 'En revisión')], 'bi-currency-exchange'),
        S('contratos', 'Contratos', 'Contratos suscritos.', [
            cod('CTO'), txt('Objeto', ['Mantenimiento de alumbrado', 'Suministro de materiales', 'Servicio de vigilancia']), txt('Contratista', ['Proveedor A (demo)', 'Contratista B (demo)']), monto('Monto'), fecha('Firma'), est('Vigente', 'En revisión', 'Finalizado')], 'bi-file-earmark-ruled'),
        S('seguimiento', 'Seguimiento de adquisiciones', 'Estado de cada proceso de compra.', [
            cod('ADQ'), txt('Proceso', ['Compra de materiales', 'Equipos de cómputo', 'Repuestos']), sel('Etapa', ['Solicitud', 'Cotización', 'Orden de compra', 'Recepción']), pct('Avance'), est('En proceso', 'Completado', 'Pendiente')], 'bi-signpost-split'),
    ]),

    M('rrhh', 'Recursos humanos y nómina', 'bi-people',
      'Personal, expedientes, asistencia, nóminas, vacaciones y reportes.', [
        S('empleados', 'Empleados', 'Personal de la alcaldía.', [
            cod('EMP'), txt('Nombre', PERSONAS), sel('Dependencia', DEPENDENCIAS), txt('Cargo', ['Analista', 'Coordinador', 'Asistente', 'Inspector']), fecha('Ingreso'), est('Activo', 'En revisión')], 'bi-person-badge'),
        S('expedientes', 'Expedientes', 'Expedientes del personal.', [
            cod('EXP'), txt('Empleado', PERSONAS), num('Documentos'), fecha('Actualización'), est('Completado', 'En revisión')], 'bi-folder2'),
        S('dependencias-cargos', 'Dependencias y cargos', 'Estructura organizativa.', [
            cod('DEP'), sel('Dependencia', DEPENDENCIAS), txt('Cargo', ['Director', 'Coordinador', 'Analista', 'Asistente']), num('Plazas'), est('Vigente')], 'bi-diagram-3'),
        S('asistencia', 'Control de asistencia', 'Asistencia (muestra).', [
            fecha('Fecha'), txt('Empleado', PERSONAS), sel('Dependencia', DEPENDENCIAS), est('Completado', 'Pendiente')], 'bi-calendar-check'),
        S('nominas', 'Nóminas', 'Períodos de nómina (sin cálculo real).', [
            cod('NOM'), sel('Período', ['1ª quincena oct 2026', '2ª quincena sep 2026']), num('Empleados'), monto('Total'), est('Cerrado', 'En proceso', 'Borrador')], 'bi-cash-coin'),
        S('beneficios-deducciones', 'Beneficios y deducciones', 'Conceptos de nómina.', [
            cod('CON'), txt('Concepto', ['Bono de alimentación', 'Seguro social', 'Aporte de vivienda', 'Préstamo']), sel('Tipo', ['Asignación', 'Deducción']), est('Vigente', 'En revisión')], 'bi-plus-slash-minus'),
        S('vacaciones', 'Vacaciones', 'Solicitudes de vacaciones.', [
            cod('VAC'), txt('Empleado', PERSONAS), fecha('Desde'), num('Días'), est('Aprobado', 'En revisión', 'Rechazado')], 'bi-sun'),
        REPORTES('RPE', ['Nómina por dependencia', 'Personal activo', 'Vacaciones programadas'], 'Reportes de personal previstos.'),
    ]),

    M('bienes', 'Bienes públicos y almacén', 'bi-box-seam',
      'Inventario de bienes municipales, activos fijos, almacenes y movimientos.', [
        S('inventario-bienes', 'Inventario de bienes municipales', 'Bienes muebles e inmuebles.', [
            cod('BIE'), txt('Descripción', ['Camioneta de servicio', 'Computador portátil', 'Escritorio', 'Planta eléctrica']), sel('Dependencia', DEPENDENCIAS), est('Activo', 'En revisión', 'Dado de baja')], 'bi-box'),
        S('activos-fijos', 'Activos fijos', 'Activos y su valor.', [
            cod('ACT'), txt('Activo', ['Camioneta de servicio', 'Planta eléctrica', 'Equipo de oficina']), fecha('Adquisición'), monto('Valor'), est('Activo', 'En revisión')], 'bi-building'),
        S('asignacion', 'Asignación de bienes', 'Bienes asignados a funcionarios.', [
            cod('ASG'), txt('Bien', ['Computador portátil', 'Camioneta de servicio']), txt('Responsable', PERSONAS), fecha('Fecha'), est('Asignado', 'Pendiente')], 'bi-person-check'),
        S('almacenes', 'Almacenes', 'Depósitos de la alcaldía.', [
            cod('ALM'), txt('Almacén', ['Almacén central', 'Depósito de obras', 'Archivo']), sel('Dependencia', DEPENDENCIAS), est('Activo', 'En revisión')], 'bi-shop'),
        S('entradas-salidas', 'Entradas y salidas', 'Movimientos de almacén.', [
            cod('MOV'), sel('Tipo', ['Entrada', 'Salida']), txt('Artículo', ['Resmas de papel', 'Cemento', 'Tinta']), num('Cantidad'), fecha('Fecha'), est('Completado', 'Pendiente')], 'bi-arrow-left-right'),
        S('existencias', 'Existencias', 'Existencias por artículo.', [
            cod('ART'), txt('Artículo', ['Resmas de papel', 'Cemento', 'Tinta', 'Bombillos']), sel('Almacén', ['Almacén central', 'Depósito de obras']), num('Existencia'), est('Disponible', 'Alerta')], 'bi-boxes'),
        S('mantenimiento', 'Mantenimiento', 'Mantenimiento de bienes.', [
            cod('MNT'), txt('Bien', ['Camioneta de servicio', 'Planta eléctrica']), sel('Tipo', ['Preventivo', 'Correctivo']), fecha('Programado'), est('Programado', 'En proceso', 'Completado')], 'bi-wrench-adjustable'),
        S('bajas-traslados', 'Bajas y traslados', 'Desincorporaciones y traslados.', [
            cod('BTR'), txt('Bien', ['Escritorio', 'Computador portátil']), sel('Tipo', ['Baja', 'Traslado']), fecha('Fecha'), est('Aprobado', 'En revisión', 'Rechazado')], 'bi-truck'),
    ]),

    M('obras', 'Obras públicas', 'bi-cone-striped',
      'Proyectos, obras en ejecución, contratistas, avance y evidencias.', [
        S('proyectos', 'Proyectos municipales', 'Proyectos de inversión.', [
            cod('PRY'), txt('Proyecto', ['Rehabilitación de vialidad', 'Plaza comunitaria', 'Mejoras de mercado']), sel('Parroquia', PARROQUIAS), monto('Presupuesto'), est('Aprobado', 'En revisión', 'Borrador')], 'bi-clipboard2'),
        S('obras-ejecucion', 'Obras en ejecución', 'Obras en curso.', [
            cod('OBR'), txt('Obra', ['Asfaltado Calle 1', 'Cancha deportiva', 'Techado de mercado']), txt('Contratista', ['Contratista A (demo)', 'Contratista B (demo)']), fecha('Inicio'), est('En ejecución', 'Paralizada', 'Finalizado')], 'bi-hammer'),
        S('contratistas', 'Contratistas', 'Registro de contratistas.', [
            cod('CNT'), txt('Razón social', ['Contratista A (demo)', 'Contratista B (demo)', 'Constructora C (demo)']), sel('Especialidad', ['Vialidad', 'Edificaciones', 'Hidráulica']), est('Activo', 'En revisión', 'Suspendido')], 'bi-building-gear'),
        S('presupuesto-obras', 'Presupuesto de obras', 'Presupuesto por obra.', [
            cod('OBR'), txt('Obra', ['Asfaltado Calle 1', 'Cancha deportiva']), monto('Presupuestado'), monto('Comprometido'), monto('Pagado'), est('Vigente', 'En revisión')], 'bi-cash-stack'),
        S('avance', 'Avance físico y financiero', 'Avance por obra.', [
            cod('OBR'), txt('Obra', ['Asfaltado Calle 1', 'Cancha deportiva', 'Techado de mercado']), pct('Avance físico'), pct('Avance financiero'), est('En rango', 'Alerta')], 'bi-graph-up'),
        S('evidencias', 'Evidencias documentales', 'Fotos, actas y valuaciones.', [
            cod('EVD'), txt('Obra', ['Asfaltado Calle 1', 'Cancha deportiva']), sel('Tipo', ['Fotografía', 'Acta', 'Valuación']), fecha('Fecha'), est('Registrado', 'En revisión')], 'bi-images'),
        S('reportes-ejecucion', 'Reportes de ejecución', 'Reportes previstos.', [
            cod('ROB'), txt('Reporte', ['Obras por parroquia', 'Avance mensual', 'Inversión ejecutada']), sel('Formato previsto', ['PDF', 'Excel']), est('Planificado')], 'bi-file-earmark-bar-graph'),
    ]),

    M('atencion', 'Atención ciudadana', 'bi-headset',
      'Solicitudes, reclamos, denuncias, incidencias y su seguimiento.', [
        S('solicitudes', 'Solicitudes', 'Solicitudes de ciudadanos.', [
            cod('SOL'), txt('Asunto', ['Constancia de residencia', 'Permiso de evento', 'Información de tributos']), sel('Canal', ['Presencial', 'Portal', 'Teléfono']), fecha('Fecha'), est('En trámite', 'Resuelto', 'Pendiente')], 'bi-inbox'),
        S('reclamos', 'Reclamos', 'Reclamos recibidos.', [
            cod('RCL'), txt('Motivo', ['Cobro duplicado', 'Error en ficha catastral', 'Demora en trámite']), sel('Dependencia', DEPENDENCIAS), fecha('Fecha'), est('En trámite', 'Resuelto', 'Vencido')], 'bi-exclamation-circle'),
        S('denuncias', 'Denuncias', 'Denuncias ciudadanas.', [
            cod('DEN'), txt('Asunto', ['Basura acumulada', 'Construcción sin permiso', 'Alumbrado dañado']), sel('Parroquia', PARROQUIAS), fecha('Fecha'), est('En revisión', 'En proceso', 'Resuelto')], 'bi-megaphone'),
        S('incidencias', 'Reportes de incidencias', 'Incidencias en la vía pública.', [
            cod('INC'), txt('Incidencia', ['Bache', 'Falla de alumbrado', 'Árbol caído']), sel('Parroquia', PARROQUIAS), sel('Prioridad', PRIORIDAD), est('Pendiente', 'En proceso', 'Resuelto')], 'bi-cone'),
        S('seguimiento', 'Seguimiento de casos', 'Estado de cada caso.', [
            cod('CAS'), txt('Caso', ['SOL-2026-0001', 'RCL-2026-0002', 'DEN-2026-0003']), sel('Responsable', DEPENDENCIAS), fecha('Última acción'), est('En proceso', 'Resuelto', 'Vencido')], 'bi-signpost-split'),
        S('respuestas', 'Respuestas y resoluciones', 'Respuestas emitidas.', [
            cod('RES'), txt('Caso', ['SOL-2026-0001', 'RCL-2026-0002']), fecha('Fecha'), txt('Funcionario', PERSONAS), est('Resuelto', 'Borrador')], 'bi-chat-left-text'),
    ]),

    M('documental', 'Gestión documental', 'bi-folder2-open',
      'Documentos, expedientes, correspondencia y archivo institucional.', [
        S('documentos', 'Documentos', 'Documentos institucionales.', [
            cod('DOC'), txt('Título', ['Ordenanza de presupuesto', 'Acta de reunión', 'Resolución interna']), sel('Tipo', ['Ordenanza', 'Acta', 'Resolución', 'Oficio']), fecha('Fecha'), est('Vigente', 'Borrador')], 'bi-file-earmark-text'),
        S('expedientes', 'Expedientes', 'Expedientes administrativos.', [
            cod('EXP'), txt('Asunto', ['Contratación de obra', 'Permiso comercial', 'Reclamo tributario']), sel('Dependencia', DEPENDENCIAS), est('Abierto', 'Cerrado')], 'bi-folder2'),
        S('correspondencia', 'Correspondencia', 'Correspondencia recibida y enviada.', [
            cod('COR'), sel('Tipo', ['Recibida', 'Enviada']), txt('Asunto', ['Solicitud de información', 'Respuesta oficial']), fecha('Fecha'), est('En trámite', 'Resuelto')], 'bi-envelope'),
        S('comunicaciones', 'Comunicaciones internas', 'Memorandos y circulares.', [
            cod('MEM'), sel('Tipo', ['Memorándum', 'Circular']), sel('Dependencia', DEPENDENCIAS), fecha('Fecha'), est('Emitido', 'Borrador')], 'bi-chat-square-text'),
        S('archivo', 'Archivo institucional', 'Archivo físico y digital.', [
            cod('ARC'), txt('Serie documental', ['Actas', 'Contratos', 'Nóminas']), sel('Ubicación', ['Archivo central', 'Digital']), num('Unidades'), est('Activo')], 'bi-archive'),
        S('clasificacion', 'Clasificación documental', 'Cuadro de clasificación.', [
            cod('CLS'), txt('Serie', ['Presupuesto', 'Recursos humanos', 'Obras']), txt('Retención', ['5 años', '10 años', 'Permanente']), est('Vigente')], 'bi-diagram-2'),
    ]),

    M('control', 'Control interno y auditoría', 'bi-shield-check',
      'Auditorías, hallazgos, observaciones, planes de acción y seguimiento.', [
        S('auditorias', 'Registro de auditorías', 'Auditorías planificadas y ejecutadas.', [
            cod('AUD'), txt('Alcance', ['Ingresos tributarios', 'Compras', 'Nómina']), sel('Dependencia', DEPENDENCIAS), fecha('Inicio'), est('Planificado', 'En proceso', 'Completado')], 'bi-clipboard-check'),
        S('hallazgos', 'Hallazgos', 'Hallazgos de auditoría.', [
            cod('HAL'), txt('Descripción', ['Falta de soporte documental', 'Retraso en conciliación']), sel('Gravedad', PRIORIDAD), est('Abierto', 'En proceso', 'Cerrado')], 'bi-search'),
        S('observaciones', 'Observaciones', 'Observaciones formuladas.', [
            cod('OBS'), txt('Observación', ['Actualizar procedimiento', 'Completar expediente']), sel('Dependencia', DEPENDENCIAS), fecha('Fecha'), est('Pendiente', 'Resuelto')], 'bi-eye'),
        S('planes-accion', 'Planes de acción', 'Acciones correctivas.', [
            cod('PLA'), txt('Acción', ['Capacitar al personal', 'Ajustar procedimiento']), txt('Responsable', PERSONAS), fecha('Vence'), pct('Avance'), est('En proceso', 'Completado', 'Vencido')], 'bi-list-check'),
        S('seguimiento-incidencias', 'Seguimiento de incidencias', 'Seguimiento de lo observado.', [
            cod('INC'), txt('Incidencia', ['Conciliación atrasada', 'Documento faltante']), sel('Prioridad', PRIORIDAD), est('Abierto', 'En proceso', 'Cerrado')], 'bi-signpost-split'),
        S('historial', 'Historial de actividades', 'Bitácora de actividades de control.', [
            fecha('Fecha'), txt('Actividad', ['Auditoría iniciada', 'Hallazgo registrado', 'Plan aprobado']), txt('Funcionario', PERSONAS), est('Registrado')], 'bi-clock-history'),
    ]),

    M('servicios', 'Servicios municipales', 'bi-building-gear',
      'Catálogo, solicitudes y tarifas de los servicios que sean competencia de la alcaldía.', [
        S('catalogo', 'Catálogo de servicios', 'Servicios que podrían ser competencia municipal.', [
            cod('SRV'), txt('Servicio', ['Aseo urbano', 'Mercados municipales', 'Cementerios', 'Mantenimiento de plazas', 'Alumbrado público']),
            sel('Competencia', ['Municipal', 'Por confirmar', 'Compartida']), sel('Dependencia', DEPENDENCIAS), est('Activo', 'En revisión')], 'bi-list-ul'),
        S('solicitudes', 'Solicitudes de servicios', 'Solicitudes recibidas.', [
            cod('SSV'), txt('Servicio', ['Aseo urbano', 'Mantenimiento de plazas', 'Cementerio']), txt('Solicitante', PERSONAS), fecha('Fecha'), est('Pendiente', 'En proceso', 'Resuelto')], 'bi-inbox'),
        S('estado-solicitudes', 'Estado de solicitudes', 'Situación de cada solicitud.', [
            cod('SSV'), sel('Etapa', ['Recibida', 'Asignada', 'En atención', 'Cerrada']), sel('Dependencia', DEPENDENCIAS), pct('Avance'), est('En proceso', 'Resuelto', 'Vencido')], 'bi-activity'),
        S('tarifas', 'Tarifas configurables', 'Tarifas por servicio (sin cálculo real).', [
            cod('TAR'), txt('Servicio', ['Aseo urbano', 'Mercados municipales', 'Cementerios']), sel('Unidad', ['Mensual', 'Por uso', 'Anual']), monto('Tarifa'), est('Vigente', 'En revisión')], 'bi-tags'),
        S('seguimiento', 'Seguimiento de atención', 'Seguimiento por solicitud.', [
            cod('SEG'), txt('Solicitud', ['SSV-2026-0001', 'SSV-2026-0002']), txt('Funcionario', PERSONAS), fecha('Última acción'), est('En proceso', 'Resuelto')], 'bi-signpost-split'),
    ], nota='Este módulo solo prepara la gestión de los servicios que sean competencia de la alcaldía. No se asume que todos los servicios públicos pertenezcan al municipio: la competencia de cada servicio debe confirmarse con el marco legal aplicable.'),

    M('planificacion', 'Planificación municipal', 'bi-bullseye',
      'Planes de gestión, objetivos, metas, indicadores y programas.', [
        S('planes', 'Planes de gestión', 'Planes estratégicos y operativos.', [
            cod('PLN'), txt('Plan', ['Plan de desarrollo local', 'Plan operativo anual']), sel('Período', ['2026', '2026-2029']), est('Vigente', 'Borrador')], 'bi-map'),
        S('objetivos', 'Objetivos', 'Objetivos de cada plan.', [
            cod('OBJ'), txt('Objetivo', ['Mejorar la recaudación', 'Ampliar cobertura de servicios']), sel('Dependencia', DEPENDENCIAS), est('Vigente', 'En revisión')], 'bi-bullseye'),
        S('metas', 'Metas', 'Metas cuantificables.', [
            cod('MET'), txt('Meta', ['Actualizar el catastro', 'Reducir tiempos de respuesta']), fecha('Fecha límite'), pct('Avance'), est('En proceso', 'Cumplido')], 'bi-flag'),
        S('indicadores', 'Indicadores', 'Indicadores de gestión.', [
            cod('IND'), txt('Indicador', ['Inmuebles actualizados', 'Casos resueltos a tiempo']), pct('Valor actual'), pct('Meta'), est('Favorable', 'En observación')], 'bi-speedometer'),
        S('programas', 'Programas', 'Programas municipales.', [
            cod('PRG'), txt('Programa', ['Embellecimiento urbano', 'Apoyo al emprendedor']), monto('Presupuesto'), est('Activo', 'En revisión')], 'bi-collection'),
        S('seguimiento-proyectos', 'Seguimiento de proyectos', 'Estado de cada proyecto.', [
            cod('PRY'), txt('Proyecto', ['Rehabilitación de vialidad', 'Plaza comunitaria']), pct('Avance'), fecha('Actualización'), est('En proceso', 'Completado', 'Vencido')], 'bi-kanban'),
    ]),

    M('transparencia', 'Transparencia y reportes', 'bi-eye',
      'Reportes consolidados y sección de transparencia para la ciudadanía.', [
        S('reportes-financieros', 'Reportes financieros', 'Reportes previstos.', [
            cod('RFI'), txt('Reporte', ['Estado financiero anual', 'Ingresos y egresos']), sel('Período', ['Mensual', 'Anual']), est('Planificado')], 'bi-cash-stack'),
        S('reportes-presupuestarios', 'Reportes presupuestarios', 'Reportes previstos.', [
            cod('RPR'), txt('Reporte', ['Ejecución presupuestaria', 'Modificaciones']), sel('Período', ['Trimestral', 'Anual']), est('Planificado')], 'bi-pie-chart'),
        S('reportes-recaudacion', 'Reportes de recaudación', 'Reportes previstos.', [
            cod('RRC'), txt('Reporte', ['Recaudación por tributo', 'Deuda pendiente']), sel('Período', ['Mensual', 'Anual']), est('Planificado')], 'bi-graph-up'),
        S('reportes-compras', 'Reportes de compras', 'Reportes previstos.', [
            cod('RCM'), txt('Reporte', ['Contrataciones del período', 'Proveedores']), sel('Período', ['Trimestral', 'Anual']), est('Planificado')], 'bi-bag'),
        S('reportes-obras', 'Reportes de obras', 'Reportes previstos.', [
            cod('ROB'), txt('Reporte', ['Obras por parroquia', 'Inversión ejecutada']), sel('Período', ['Trimestral', 'Anual']), est('Planificado')], 'bi-cone-striped'),
        S('indicadores-gestion', 'Indicadores de gestión', 'Indicadores para publicar.', [
            cod('IGE'), txt('Indicador', ['Recaudación vs. meta', 'Obras terminadas']), pct('Valor'), est('Favorable', 'En observación')], 'bi-speedometer2'),
        S('transparencia', 'Sección de transparencia', 'Documentos a publicar en el portal ciudadano (aún sin publicar).', [
            cod('PUB'), txt('Documento', ['Presupuesto anual', 'Rendición de cuentas', 'Lista de contratos']), sel('Categoría', ['Finanzas', 'Compras', 'Obras']), est('Borrador', 'Planificado')], 'bi-megaphone'),
    ]),

    M('configuracion', 'Configuración institucional', 'bi-gear-wide-connected',
      'Datos de la alcaldía, dependencias, parámetros, usuarios y permisos.', [
        FORM('datos-alcaldia', 'Datos de la alcaldía', 'Identificación institucional.', [
            ('Nombre de la alcaldía', 'text', 'Alcaldía del Municipio Sucre (demo)'), ('RIF', 'text', 'G-00000000-0 (demo)'),
            ('Estado', 'text', 'Estado de muestra'), ('Municipio', 'text', 'Sucre (demo)'),
            ('Dirección', 'text', 'Av. Principal, Edificio Municipal (demo)')], 'bi-building'),
        FORM('logo', 'Logo institucional', 'Escudo o logo que se mostrará en reportes y en el portal.', [
            ('Logo (PNG/SVG)', 'file', ''), ('Texto alternativo', 'text', 'Escudo de la alcaldía')], 'bi-image'),
        FORM('contacto', 'Información de contacto', 'Datos públicos de contacto.', [
            ('Teléfono', 'tel', '0000-0000000 (demo)'), ('Correo institucional', 'email', 'contacto@ejemplo.gob.ve (demo)'),
            ('Horario de atención', 'text', 'Lunes a viernes, 8:00 a 16:00 (demo)'), ('Redes sociales', 'text', '@alcaldia_demo')], 'bi-telephone'),
        S('dependencias', 'Dependencias', 'Estructura de dependencias.', [
            cod('DEP'), sel('Dependencia', DEPENDENCIAS), txt('Responsable', PERSONAS), est('Activo', 'En revisión')], 'bi-diagram-3'),
        FORM('parametros', 'Parámetros generales', 'Parámetros que regirán el sistema (sin efecto todavía).', [
            ('Ejercicio fiscal vigente', 'select', ['2026', '2025']), ('Moneda', 'select', ['Bolívar (Bs.)']),
            ('Formato de fecha', 'select', ['dd/mm/aaaa']), ('Decimales', 'number', '2')], 'bi-sliders'),
        S('usuarios-roles', 'Usuarios y roles', 'Vista de muestra. La gestión real de usuarios ya existe en el ERP.', [
            cod('USR'), txt('Funcionario', PERSONAS), sel('Rol', ['Administrador', 'Gerente', 'Contador', 'Consulta']), sel('Dependencia', DEPENDENCIAS), est('Activo', 'Inactiva')], 'bi-person-gear',
          enlace_existente=('Ir a Usuarios del ERP (funcional)', 'accounts:user_list')),
        S('permisos', 'Permisos', 'Matriz de permisos por rol (muestra).', [
            sel('Rol', ['Administrador', 'Gerente', 'Contador', 'Consulta']), txt('Módulo', ['Presupuesto', 'Tesorería', 'Tributos', 'Compras']), sel('Ver', ['Sí', 'No']), sel('Crear', ['Sí', 'No']), sel('Aprobar', ['Sí', 'No'])], 'bi-key',
          enlace_existente=('Ir a Roles y privilegios del ERP (funcional)', 'security:roles')),
        FORM('preferencias', 'Preferencias del sistema', 'Preferencias de interfaz (sin efecto todavía).', [
            ('Idioma', 'select', ['Español']), ('Zona horaria', 'select', ['America/Caracas']),
            ('Notificaciones por correo', 'switch', ''), ('Mostrar avisos de ayuda', 'switch', '')], 'bi-toggles'),
    ]),
]

# ------------------------------------------------------------ índices

POR_SLUG = {m['slug']: m for m in MODULOS}
for _m in MODULOS:
    _m['seccion_por_slug'] = {s['slug']: s for s in _m['secciones']}


def obtener_modulo(slug):
    return POR_SLUG.get(slug)


def obtener_seccion(modulo_slug, seccion_slug):
    m = POR_SLUG.get(modulo_slug)
    if m is None:
        return None, None
    return m, m['seccion_por_slug'].get(seccion_slug)


def total_secciones():
    return sum(len(m['secciones']) for m in MODULOS)

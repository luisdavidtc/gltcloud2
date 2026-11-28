"""
Contenido de DEMOSTRACIÓN del Portal Ciudadano (GLT Cloud Municipal, Fase 1).

Python puro (sin Django). TODO es ficticio y está pensado para ser
reemplazado por llamadas a la API del backend de GLT Cloud
(ver portal_ciudadano/README_PORTAL.md, sección "Contrato de API previsto"):
la vista deja de leer este módulo y consulta `/api/portal/v1/...`.
No contiene datos reales de personas ni de ninguna alcaldía.
"""

INSTITUCION = {
    'nombre': 'Alcaldía del Municipio Sucre',
    'corto': 'Alcaldía de Sucre',
    'lema': 'Portal Ciudadano — trámites y servicios en línea',
    'direccion': 'Av. Principal, Edificio Municipal (dato de demostración)',
    'telefono': '0000-0000000 (demostración)',
    'correo': 'contacto@ejemplo.gob.ve (demostración)',
    'horario': 'Lunes a viernes, 8:00 a. m. a 4:00 p. m. (demostración)',
    'dominio_ref': 'portalciudadano.alcaldiamunicipiosucre.gov.ve',
}

CIUDADANO = {'nombre': 'María Demostración', 'documento': 'V-00.000.000 (demo)', 'correo': 'ciudadano.demo@ejemplo.com'}

# Estado -> color Bootstrap (lo no listado se muestra en gris).
COLOR_ESTADO = {
    'Pagado': 'success', 'Al día': 'success', 'Resuelto': 'success', 'Aprobado': 'success', 'Publicado': 'success',
    'Disponible': 'success', 'Completado': 'success', 'Vigente': 'success',
    'Pendiente': 'warning', 'En trámite': 'warning', 'En revisión': 'warning', 'Parcial': 'warning', 'En proceso': 'warning',
    'Vencido': 'danger', 'Rechazado': 'danger',
    'Muestra': 'info', 'Nuevo': 'info', 'Leída': 'secondary',
}

# ------------------------------------------------------------ navegación

NAV = [
    {'etiqueta': 'Inicio', 'clave': 'inicio'},
    {'etiqueta': 'Trámites y servicios', 'hijos': [
        ('Catálogo de trámites', 'tramites'), ('Solicitar turno o cita', 'cita'),
        ('Seguimiento de solicitudes', 'tramites_seguimiento'), ('Preguntas frecuentes', 'faq')]},
    {'etiqueta': 'Catastro y tributos', 'hijos': [
        ('Consulta de inmuebles', 'catastro'), ('Resumen de obligaciones', 'tributos_resumen'),
        ('Conceptos tributarios', 'tributos_conceptos'), ('Historial de movimientos', 'tributos_movimientos')]},
    {'etiqueta': 'Pagos', 'hijos': [
        ('Seleccionar obligaciones', 'pago_seleccion'), ('Comprobantes', 'pago_comprobantes')]},
    {'etiqueta': 'La alcaldía', 'hijos': [
        ('Acerca de la alcaldía', 'acerca'), ('Dependencias', 'dependencias'), ('Autoridades', 'autoridades'),
        ('Noticias', 'noticias'), ('Avisos oficiales', 'avisos'), ('Transparencia', 'transparencia'),
        ('Documentos públicos', 'documentos'), ('Contacto', 'contacto')]},
]

MENU_CUENTA = [
    ('Panel personal', 'panel', 'bi-grid'), ('Mi perfil', 'perfil', 'bi-person'),
    ('Inmuebles asociados', 'inmuebles', 'bi-house'), ('Estado de cuenta', 'estado_cuenta', 'bi-file-earmark-text'),
    ('Obligaciones', 'obligaciones', 'bi-receipt'), ('Historial de pagos', 'historial_pagos', 'bi-clock-history'),
    ('Recibos', 'recibos', 'bi-file-earmark-check'), ('Solicitudes y trámites', 'solicitudes', 'bi-inbox'),
    ('Reclamos e incidencias', 'reclamos', 'bi-exclamation-circle'), ('Notificaciones', 'notificaciones', 'bi-bell'),
    ('Seguimiento', 'seguimiento', 'bi-signpost-split'),
]

ACCESOS_RAPIDOS = [
    ('Consultar mis obligaciones', 'obligaciones', 'bi-receipt'), ('Pagar (demostración)', 'pago_seleccion', 'bi-credit-card'),
    ('Estado de cuenta', 'estado_cuenta', 'bi-file-earmark-text'), ('Consulta de inmuebles', 'catastro', 'bi-house'),
    ('Catálogo de trámites', 'tramites', 'bi-journal-text'), ('Solicitar una cita', 'cita', 'bi-calendar-check'),
    ('Seguimiento de solicitudes', 'tramites_seguimiento', 'bi-signpost-split'), ('Reclamos e incidencias', 'reclamos', 'bi-megaphone'),
]

NOTICIAS = [
    ('12 oct 2026', 'Jornada de actualización catastral', 'Se abre el período de actualización de fichas de inmuebles (texto de demostración).'),
    ('08 oct 2026', 'Mejoras en la vialidad del casco central', 'Resumen de ejemplo de una obra municipal en ejecución.'),
    ('02 oct 2026', 'Nuevo horario de atención al ciudadano', 'Aviso de ejemplo sobre horarios de atención.'),
]
AVISOS = [
    ('Vence el plazo de pago con descuento (demostración)', 'Aviso oficial de ejemplo', 'Pendiente'),
    ('Convocatoria a consulta pública (demostración)', 'Aviso oficial de ejemplo', 'Vigente'),
    ('Mantenimiento programado del portal (demostración)', 'Aviso técnico de ejemplo', 'Vigente'),
]
CALENDARIO = [
    ('05', 'NOV', 'Jornada de atención tributaria'), ('12', 'NOV', 'Sesión pública del Concejo (demo)'),
    ('20', 'NOV', 'Operativo de aseo urbano (demo)'), ('28', 'NOV', 'Feria de emprendedores (demo)'),
]

# ------------------------------------------------------------ trámites / inmuebles

TRAMITES = [
    {'slug': 'constancia-residencia', 'titulo': 'Constancia de residencia', 'icono': 'bi-house-check', 'dependencia': 'Atención al Ciudadano',
     'descripcion': 'Documento que acredita el domicilio de una persona en el municipio.', 'plazo': '5 días hábiles (demo)',
     'requisitos': ['Cédula de identidad vigente', 'Comprobante de domicilio', 'Planilla de solicitud'],
     'pasos': ['Completar la solicitud', 'Adjuntar requisitos', 'Revisión por la dependencia', 'Retiro del documento']},
    {'slug': 'solvencia-municipal', 'titulo': 'Solvencia municipal', 'icono': 'bi-patch-check', 'dependencia': 'Hacienda Municipal',
     'descripcion': 'Constancia de estar al día con las obligaciones municipales.', 'plazo': '3 días hábiles (demo)',
     'requisitos': ['Cédula o RIF', 'Código del inmueble o contribuyente'],
     'pasos': ['Verificación de obligaciones', 'Aprobación', 'Emisión (no disponible en la demostración)']},
    {'slug': 'permiso-construccion', 'titulo': 'Permiso de construcción', 'icono': 'bi-building', 'dependencia': 'Obras y Servicios Públicos',
     'descripcion': 'Autorización para construir, ampliar o remodelar un inmueble.', 'plazo': '20 días hábiles (demo)',
     'requisitos': ['Documento de propiedad', 'Planos', 'Solvencia municipal', 'Cédula del solicitante'],
     'pasos': ['Presentar la solicitud', 'Inspección', 'Revisión técnica', 'Emisión del permiso']},
    {'slug': 'patente-comercio', 'titulo': 'Licencia de actividad económica', 'icono': 'bi-shop', 'dependencia': 'Hacienda Municipal',
     'descripcion': 'Registro y licencia para ejercer una actividad comercial.', 'plazo': '10 días hábiles (demo)',
     'requisitos': ['RIF', 'Documento constitutivo', 'Zonificación del local'],
     'pasos': ['Registro del contribuyente', 'Verificación', 'Aprobación', 'Emisión']},
    {'slug': 'permiso-evento', 'titulo': 'Permiso para eventos', 'icono': 'bi-calendar-event', 'dependencia': 'Despacho del Alcalde',
     'descripcion': 'Autorización para eventos públicos o privados con afluencia.', 'plazo': '7 días hábiles (demo)',
     'requisitos': ['Descripción del evento', 'Lugar y fecha', 'Cédula del responsable'],
     'pasos': ['Solicitud', 'Revisión', 'Respuesta']},
    {'slug': 'cementerio', 'titulo': 'Servicios de cementerio', 'icono': 'bi-flower1', 'dependencia': 'Servicios Municipales',
     'descripcion': 'Trámites relacionados con los cementerios municipales (si es competencia municipal).', 'plazo': 'Variable (demo)',
     'requisitos': ['Documento de identidad', 'Acta o documento de respaldo'],
     'pasos': ['Solicitud', 'Verificación', 'Respuesta']},
]

INMUEBLES = {
    'INM-2026-0001': {'direccion': 'Calle 1, Sector El Centro', 'parroquia': 'Parroquia Centro', 'uso': 'Residencial',
                      'terreno': '250 m²', 'construccion': '180 m²', 'avaluo': 'Bs. 1.250.000,00 (muestra)', 'estado': 'Al día'},
    'INM-2026-0002': {'direccion': 'Av. Principal, Urb. Norte', 'parroquia': 'Parroquia Norte', 'uso': 'Comercial',
                      'terreno': '400 m²', 'construccion': '320 m²', 'avaluo': 'Bs. 3.890.000,00 (muestra)', 'estado': 'Pendiente'},
}

# ------------------------------------------------------------ constructores de páginas

PAGINAS = {}


def _p(clave, ruta, tipo, titulo, descripcion='', area='', **datos):
    PAGINAS[clave] = dict(clave=clave, ruta=ruta, tipo=tipo, titulo=titulo, descripcion=descripcion, area=area, **datos)


def _campo(etiqueta, tipo='text', valor='', opciones=(), ancho='col-md-6', requerido=False):
    return dict(etiqueta=etiqueta, tipo=tipo, valor=valor, opciones=list(opciones), ancho=ancho, requerido=requerido)


F_PERSONA = [_campo('Nombres', requerido=True), _campo('Apellidos', requerido=True),
             _campo('Tipo de documento', 'select', opciones=['Cédula (V)', 'Cédula (E)', 'RIF', 'Pasaporte']),
             _campo('Número de documento', requerido=True), _campo('Correo electrónico', 'email'), _campo('Teléfono', 'tel')]

# ---- Acceso (solo estructura visual: no se guarda nada, no hay sesión real)
_p('registro', 'acceso/registro/', 'form', 'Registro ciudadano',
   'Crea tu cuenta para consultar tus inmuebles, obligaciones y trámites.', 'acceso',
   campos=F_PERSONA + [_campo('Contraseña', 'password'), _campo('Confirmar contraseña', 'password')],
   boton='Crear cuenta (demostración)', aviso='Formulario de demostración: no se crea ninguna cuenta ni se guarda ningún dato personal.',
   enlaces=[('¿Ya tienes cuenta? Ingresar', 'ingresar')])
_p('ingresar', 'acceso/ingresar/', 'form', 'Iniciar sesión', 'Ingresa con tu documento y contraseña.', 'acceso',
   campos=[_campo('Documento o correo', ancho='col-12'), _campo('Contraseña', 'password', ancho='col-12')],
   boton='Ingresar (demostración)', aviso='Inicio de sesión de demostración: no existe autenticación real todavía.',
   enlaces=[('¿Olvidaste tu contraseña?', 'recuperar'), ('Crear una cuenta', 'registro'), ('Ver el área ciudadana de ejemplo', 'panel')])
_p('recuperar', 'acceso/recuperar/', 'form', 'Recuperar contraseña', 'Te enviaremos instrucciones para restablecerla.', 'acceso',
   campos=[_campo('Correo electrónico registrado', 'email', ancho='col-12')],
   boton='Enviar instrucciones (demostración)', aviso='Solo estructura visual: no se envía ningún correo.',
   enlaces=[('Volver a iniciar sesión', 'ingresar')])

# ---- Área ciudadana (datos de muestra del ciudadano de demostración)
_p('panel', 'mi-cuenta/', 'tarjetas', 'Panel personal', 'Resumen de tu situación con la alcaldía (datos de muestra).', 'cuenta',
   resumen=[('Inmuebles asociados', '2', 'bi-house'), ('Obligaciones pendientes', '3', 'bi-receipt'),
            ('Solicitudes en trámite', '1', 'bi-inbox'), ('Notificaciones nuevas', '2', 'bi-bell')],
   tarjetas=[('Obligaciones', 'Consulta lo que debes a la alcaldía.', 'bi-receipt', 'obligaciones'),
             ('Estado de cuenta', 'Resumen de cargos y pagos.', 'bi-file-earmark-text', 'estado_cuenta'),
             ('Solicitudes y trámites', 'Sigue el avance de tus trámites.', 'bi-inbox', 'solicitudes'),
             ('Notificaciones', 'Avisos de la alcaldía.', 'bi-bell', 'notificaciones')])
_p('perfil', 'mi-cuenta/perfil/', 'form', 'Mi perfil', 'Datos básicos del ciudadano (muestra).', 'cuenta',
   campos=[_campo('Nombres', valor='María'), _campo('Apellidos', valor='Demostración'),
           _campo('Documento', valor='V-00.000.000 (demo)'), _campo('Correo electrónico', 'email', 'ciudadano.demo@ejemplo.com'),
           _campo('Teléfono', 'tel', '0000-0000000'), _campo('Dirección', valor='Calle 1, Sector El Centro (demo)', ancho='col-12')],
   boton='Guardar cambios (demostración)', aviso='Perfil de demostración: los cambios no se guardan.')
_p('inmuebles', 'mi-cuenta/inmuebles/', 'tabla', 'Inmuebles asociados', 'Inmuebles vinculados a tu cuenta (muestra).', 'cuenta',
   columnas=['Código', 'Dirección', 'Parroquia', 'Uso', 'Estado'], estado_col=4,
   filas=[['INM-2026-0001', 'Calle 1, Sector El Centro', 'Parroquia Centro', 'Residencial', 'Al día'],
          ['INM-2026-0002', 'Av. Principal, Urb. Norte', 'Parroquia Norte', 'Comercial', 'Pendiente']],
   accion=('Ver ficha', 'ficha_inmueble', 0))
_p('estado_cuenta', 'mi-cuenta/estado-cuenta/', 'tabla', 'Estado de cuenta tributario', 'Cargos y pagos de muestra. No tiene validez fiscal.', 'cuenta',
   resumen=[('Total facturado (muestra)', 'Bs. 410.000,00', 'bi-receipt'), ('Total pagado (muestra)', 'Bs. 250.000,00', 'bi-cash'),
            ('Saldo (muestra)', 'Bs. 160.000,00', 'bi-wallet2')],
   columnas=['Fecha', 'Concepto', 'Cargo', 'Pago', 'Saldo'], der=[2, 3, 4],
   filas=[['01/01/2026', 'Inmuebles urbanos — 2026', 'Bs. 250.000,00', '—', 'Bs. 250.000,00'],
          ['15/02/2026', 'Pago de muestra', '—', 'Bs. 250.000,00', 'Bs. 0,00'],
          ['01/07/2026', 'Aseo urbano — 2º semestre', 'Bs. 60.000,00', '—', 'Bs. 60.000,00'],
          ['01/09/2026', 'Actividad económica — 3º trim.', 'Bs. 100.000,00', '—', 'Bs. 160.000,00']])
_p('obligaciones', 'mi-cuenta/obligaciones/', 'tabla', 'Obligaciones municipales', 'Obligaciones de muestra. No se calculan montos reales.', 'cuenta',
   columnas=['Código', 'Concepto', 'Vence', 'Monto', 'Estado'], estado_col=4, der=[3],
   filas=[['OBL-0001', 'Aseo urbano — 2º semestre', '31/10/2026', 'Bs. 60.000,00', 'Vencido'],
          ['OBL-0002', 'Actividad económica — 3º trim.', '15/11/2026', 'Bs. 100.000,00', 'Pendiente'],
          ['OBL-0003', 'Inmuebles urbanos — 2026', '15/02/2026', 'Bs. 250.000,00', 'Pagado']],
   accion=('Pagar (demo)', 'pago_seleccion', None))
_p('historial_pagos', 'mi-cuenta/pagos/', 'tabla', 'Historial de pagos', 'Historial de demostración: no corresponde a pagos reales.', 'cuenta',
   columnas=['Fecha', 'Concepto', 'Método', 'Monto', 'Estado'], estado_col=4, der=[3],
   filas=[['15/02/2026', 'Inmuebles urbanos — 2026', 'Transferencia', 'Bs. 250.000,00', 'Muestra']])
_p('recibos', 'mi-cuenta/recibos/', 'tabla', 'Recibos', 'Recibos de muestra, sin validez legal ni fiscal.', 'cuenta',
   columnas=['N.º', 'Concepto', 'Fecha', 'Monto', 'Estado'], estado_col=4, der=[3],
   filas=[['REC-DEMO-0001', 'Inmuebles urbanos — 2026', '15/02/2026', 'Bs. 250.000,00', 'Muestra']],
   accion=('Descargar', None, None), nota='La descarga de recibos se habilitará cuando exista la integración real.')
_p('solicitudes', 'mi-cuenta/solicitudes/', 'tabla', 'Solicitudes y trámites', 'Tus solicitudes (muestra).', 'cuenta',
   columnas=['N.º', 'Trámite', 'Fecha', 'Estado'], estado_col=3,
   filas=[['SOL-DEMO-0001', 'Constancia de residencia', '10/10/2026', 'En trámite'],
          ['SOL-DEMO-0002', 'Solvencia municipal', '02/09/2026', 'Resuelto']],
   accion=('Seguimiento', 'seguimiento', None))
_p('reclamos', 'mi-cuenta/reclamos/', 'tabla', 'Reclamos e incidencias', 'Reclamos e incidencias reportados (muestra).', 'cuenta',
   columnas=['N.º', 'Asunto', 'Fecha', 'Estado'], estado_col=3,
   filas=[['RCL-DEMO-0001', 'Falla de alumbrado en la calle', '05/10/2026', 'En proceso'],
          ['RCL-DEMO-0002', 'Cobro duplicado', '20/09/2026', 'Resuelto']],
   boton_nuevo='Nuevo reclamo (demostración)')
_p('notificaciones', 'mi-cuenta/notificaciones/', 'tabla', 'Notificaciones', 'Avisos de la alcaldía (muestra).', 'cuenta',
   columnas=['Fecha', 'Asunto', 'Estado'], estado_col=2,
   filas=[['12/10/2026', 'Tu solicitud SOL-DEMO-0001 está en revisión', 'Nuevo'],
          ['08/10/2026', 'Tienes una obligación próxima a vencer', 'Nuevo'],
          ['01/10/2026', 'Bienvenida al portal ciudadano', 'Leída']])
_p('seguimiento', 'mi-cuenta/seguimiento/', 'timeline', 'Seguimiento de solicitudes', 'Avance de una solicitud de ejemplo.', 'cuenta',
   pasos=[('Solicitud recibida', '10/10/2026', 'Completado'), ('Documentos verificados', '11/10/2026', 'Completado'),
          ('Revisión por la dependencia', '12/10/2026', 'En proceso'), ('Respuesta al ciudadano', 'Pendiente', 'Pendiente')])

# ---- Catastro y tributos
_p('catastro', 'catastro/', 'tabla', 'Consulta de inmuebles', 'Busca un inmueble por código o dirección (sobre datos de muestra).', 'catastro',
   buscable=True, columnas=['Código', 'Dirección', 'Parroquia', 'Uso'],
   filas=[['INM-2026-0001', 'Calle 1, Sector El Centro', 'Parroquia Centro', 'Residencial'],
          ['INM-2026-0002', 'Av. Principal, Urb. Norte', 'Parroquia Norte', 'Comercial'],
          ['INM-2026-0003', 'Calle 5, Sector Sur', 'Parroquia Sur', 'Terreno']],
   accion=('Ver ficha', 'ficha_inmueble', 0))
_p('tributos_resumen', 'tributos/resumen/', 'tarjetas', 'Resumen de obligaciones', 'Visión general de tus obligaciones (muestra).', 'tributos',
   resumen=[('Pendientes', '2', 'bi-hourglass-split'), ('Vencidas', '1', 'bi-exclamation-triangle'), ('Total por pagar (muestra)', 'Bs. 160.000,00', 'bi-wallet2')],
   tarjetas=[('Detalle por concepto', 'Qué incluye cada obligación.', 'bi-list-ul', 'tributos_conceptos'),
             ('Historial de movimientos', 'Cargos y pagos registrados.', 'bi-clock-history', 'tributos_movimientos'),
             ('Pagar mis obligaciones', 'Flujo de pago de demostración.', 'bi-credit-card', 'pago_seleccion')])
_p('tributos_conceptos', 'tributos/conceptos/', 'tabla', 'Detalle de conceptos tributarios', 'Conceptos de muestra; sin cálculo real.', 'tributos',
   columnas=['Concepto', 'Base', 'Periodicidad', 'Monto (muestra)'], der=[3],
   filas=[['Inmuebles urbanos', 'Avalúo del inmueble', 'Anual', 'Bs. 250.000,00'], ['Aseo urbano', 'Tarifa por servicio', 'Semestral', 'Bs. 60.000,00'],
          ['Actividad económica', 'Ingresos declarados', 'Trimestral', 'Bs. 100.000,00']])
_p('tributos_movimientos', 'tributos/movimientos/', 'tabla', 'Historial de movimientos', 'Movimientos de muestra.', 'tributos',
   columnas=['Fecha', 'Movimiento', 'Monto', 'Estado'], estado_col=3, der=[2],
   filas=[['01/09/2026', 'Cargo: Actividad económica', 'Bs. 100.000,00', 'Pendiente'], ['01/07/2026', 'Cargo: Aseo urbano', 'Bs. 60.000,00', 'Vencido'],
          ['15/02/2026', 'Pago de muestra', 'Bs. 250.000,00', 'Muestra']])

# ---- Pagos (SIMULACIÓN: no hay pasarela, no se registra nada)
_p('pago_seleccion', 'pagos/', 'tabla', 'Paso 1: selecciona las obligaciones', 'Elige qué deseas pagar (simulación).', 'pagos', paso=1,
   columnas=['Código', 'Concepto', 'Vence', 'Monto'], der=[3], seleccionable=True,
   filas=[['OBL-0001', 'Aseo urbano — 2º semestre', '31/10/2026', 'Bs. 60.000,00'], ['OBL-0002', 'Actividad económica — 3º trim.', '15/11/2026', 'Bs. 100.000,00']],
   siguiente=('Continuar', 'pago_resumen'))
_p('pago_resumen', 'pagos/resumen/', 'detalle', 'Paso 2: resumen del monto por pagar', 'Revisa el detalle (simulación).', 'pagos', paso=2,
   lineas=[('Aseo urbano — 2º semestre', 'Bs. 60.000,00'), ('Actividad económica — 3º trim.', 'Bs. 100.000,00')],
   total=('Total por pagar (muestra)', 'Bs. 160.000,00'), siguiente=('Elegir método de pago', 'pago_metodo'), anterior=('Volver', 'pago_seleccion'))
_p('pago_metodo', 'pagos/metodo/', 'opciones', 'Paso 3: método de pago', 'Los métodos son ilustrativos; no hay pasarela conectada.', 'pagos', paso=3,
   opciones=[('Transferencia bancaria', 'bi-bank', 'Integración bancaria pendiente'), ('Tarjeta de débito', 'bi-credit-card', 'Pasarela pendiente'),
             ('Pago móvil', 'bi-phone', 'Integración pendiente'), ('Efectivo en taquilla', 'bi-cash', 'Se pagaría presencialmente')],
   siguiente=('Simular resultado', 'pago_resultado'), anterior=('Volver', 'pago_resumen'))
_p('pago_resultado', 'pagos/resultado/', 'resultado', 'Paso 4: resultado de pago de demostración', '', 'pagos', paso=4)
_p('pago_comprobantes', 'pagos/comprobantes/', 'tabla', 'Comprobantes', 'Espacio reservado para tus comprobantes de pago futuros.', 'pagos',
   columnas=['N.º', 'Concepto', 'Fecha', 'Estado'], estado_col=3,
   filas=[['COMP-DEMO-0001', 'Comprobante de muestra (sin validez)', '15/02/2026', 'Muestra']],
   accion=('Descargar', None, None), nota='Los comprobantes válidos solo se emitirán cuando exista la integración real de pagos.')

# ---- Trámites y servicios
_p('tramites', 'tramites/', 'tramites', 'Catálogo de trámites', 'Busca el trámite que necesitas.', 'tramites', buscable=True)
_p('cita', 'tramites/cita/', 'form', 'Solicitud de turno o cita', 'Reserva un turno de atención presencial (estructura visual).', 'tramites',
   campos=[_campo('Nombre completo'), _campo('Documento'), _campo('Trámite', 'select', opciones=[t['titulo'] for t in TRAMITES]),
           _campo('Dependencia', 'select', opciones=['Atención al Ciudadano', 'Hacienda Municipal', 'Catastro']),
           _campo('Fecha deseada', 'date'), _campo('Horario', 'select', opciones=['Mañana', 'Tarde'])],
   boton='Solicitar cita (demostración)', aviso='Estructura visual: no se reserva ningún turno.')
_p('tramites_seguimiento', 'tramites/seguimiento/', 'timeline', 'Seguimiento de solicitudes', 'Consulta el avance con tu número de solicitud (ejemplo).', 'tramites',
   buscador_codigo=True, pasos=[('Solicitud recibida', '10/10/2026', 'Completado'), ('Revisión de requisitos', '11/10/2026', 'Completado'),
                                ('Evaluación', '12/10/2026', 'En proceso'), ('Respuesta', 'Pendiente', 'Pendiente')])
_p('faq', 'tramites/preguntas-frecuentes/', 'faq', 'Preguntas frecuentes', 'Respuestas de ejemplo.', 'tramites',
   preguntas=[('¿Cómo me registro en el portal?', 'Desde “Registro ciudadano” (en esta demostración no se crea ninguna cuenta).'),
              ('¿Puedo pagar mis impuestos en línea?', 'Es un objetivo futuro; hoy solo existe un flujo de pago de demostración.'),
              ('¿Dónde veo el estado de mi trámite?', 'En “Seguimiento de solicitudes”.'),
              ('¿Qué documentos necesito?', 'Cada trámite del catálogo indica sus requisitos.')])
_p('contacto', 'contacto/', 'contacto', 'Canales de contacto', 'Formas de comunicarte con la alcaldía (datos de demostración).', 'tramites')

# ---- Información institucional
_p('acerca', 'alcaldia/acerca/', 'texto', 'Acerca de la alcaldía', '', 'alcaldia',
   secciones=[('Misión', 'Texto de demostración sobre la misión de la alcaldía.'), ('Visión', 'Texto de demostración sobre la visión institucional.'),
              ('Marco de actuación', 'Descripción de ejemplo de las competencias municipales.')])
_p('dependencias', 'alcaldia/dependencias/', 'tarjetas', 'Dependencias', 'Direcciones y oficinas de la alcaldía (demostración).', 'alcaldia',
   tarjetas=[(n, 'Descripción de ejemplo de la dependencia.', 'bi-diagram-3', None) for n in
             ['Despacho del Alcalde', 'Hacienda Municipal', 'Catastro', 'Obras y Servicios Públicos', 'Atención al Ciudadano', 'Consultoría Jurídica']])
_p('autoridades', 'alcaldia/autoridades/', 'tarjetas', 'Autoridades y cargos', 'Cargos institucionales con datos de demostración.', 'alcaldia',
   tarjetas=[('Alcalde / Alcaldesa (demo)', 'Nombre de demostración', 'bi-person-badge', None), ('Director de Hacienda (demo)', 'Nombre de demostración', 'bi-person-badge', None),
             ('Directora de Catastro (demo)', 'Nombre de demostración', 'bi-person-badge', None), ('Consultor Jurídico (demo)', 'Nombre de demostración', 'bi-person-badge', None)])
_p('noticias', 'noticias/', 'noticias', 'Noticias', 'Noticias de demostración.', 'alcaldia')
_p('avisos', 'avisos/', 'tabla', 'Avisos oficiales', 'Avisos de ejemplo.', 'alcaldia',
   columnas=['Aviso', 'Tipo', 'Estado'], estado_col=2, filas=[list(a) for a in AVISOS])
_p('transparencia', 'transparencia/', 'tarjetas', 'Transparencia', 'Información pública que se publicará (aún sin contenido real).', 'alcaldia',
   tarjetas=[('Presupuesto', 'Presupuesto anual y su ejecución.', 'bi-pie-chart', 'documentos'), ('Contrataciones', 'Procesos de compra y contratos.', 'bi-bag-check', 'documentos'),
             ('Obras', 'Proyectos y avance de obras.', 'bi-cone-striped', 'documentos'), ('Rendición de cuentas', 'Informes de gestión.', 'bi-journal-check', 'documentos')])
_p('documentos', 'documentos/', 'tabla', 'Documentos públicos', 'Documentos de muestra (no son documentos oficiales).', 'alcaldia',
   buscable=True, columnas=['Documento', 'Categoría', 'Fecha', 'Estado'], estado_col=3,
   filas=[['Presupuesto anual (muestra)', 'Finanzas', '01/01/2026', 'Muestra'], ['Rendición de cuentas (muestra)', 'Gestión', '30/06/2026', 'Muestra'],
          ['Lista de contratos (muestra)', 'Compras', '30/09/2026', 'Muestra']],
   accion=('Descargar', None, None), nota='Los documentos reales se publicarán cuando se conecte el backend.')

from collections import Counter
from datetime import datetime, time
import re
from decimal import Decimal
from hashlib import sha256

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from accounting.models import AsientoContable, CuentaContable, EstadoAsiento, TipoAsiento
from accounting.services_movimientos import crear_asiento
from clients.models import Client, ClienteEmpresa, TipoIdentificacion, TipoPersona
from core.normalizacion import normalizar_direccion_colombiana, normalizar_texto
from creditos.models import Credito
from creditos.services import CODIGO_CLIENTE_MOSTRADOR, _ajustar_saldo_cliente, _registrar_movimiento
from providers.models import Proveedor, ProveedorEmpresa
from purchases.models import Compra, CuentaPorPagar
from sales.models import Sale
from tenants.models import Empresa

from . import tesoreria
from .migraciones_archivos import clave_encabezado, leer_archivo
from .migraciones_campos import CAMPOS, CLIENTE, PROVEEDOR, T, TIPOS_SALDOS
from .models import InvoiceSettings, MigracionEmpresa, MovimientoMetodoPago, PaymentMethod

CERO = Decimal('0.00')
SIN_NORMALIZAR = frozenset((
    'documento', 'nit', 'tercero', 'factura', 'telefono', 'celular', 'whatsapp',
    'correo', 'email', 'digito_verificacion', 'pagina_web',
))
TIPOS_DOCUMENTO = {
    'cc': 'cedula_ciudadania', 'ce': 'cedula_extranjeria', 'ti': 'tarjeta_identidad',
    'rc': 'registro_civil', **{clave_encabezado(rotulo): clave for clave, rotulo in TipoIdentificacion.choices},
}
CATALOGOS = {
    T.CLIENTES: (Client, CLIENTE.split(), 'documento', ClienteEmpresa, ('limite_credito',)),
    T.PROVEEDORES: (Proveedor, PROVEEDOR.split(), 'nit', ProveedorEmpresa, ('condicion_pago_dias', 'cupo_credito')),
}


def detectar_mapeo(tipo, encabezados):
    columnas = [clave_encabezado(nombre) for nombre in encabezados]
    mapa = {}
    for campo in CAMPOS[tipo]:
        for candidato in (campo.clave, campo.etiqueta, *campo.alias):
            clave = clave_encabezado(candidato)
            posibles = [i for i, columna in enumerate(columnas) if columna == clave and i not in mapa.values()]
            if len(posibles) == 1:
                mapa[campo.clave] = posibles[0]
                break
    return mapa


def cargar_lote(empresa, usuario, tipo, nombre, contenido, fecha_corte):
    if tipo not in CAMPOS:
        raise ValueError('Selecciona un tipo de migración.')
    if tipo in TIPOS_SALDOS and (not fecha_corte or fecha_corte > timezone.localdate()):
        raise ValueError('Indica una fecha de corte válida, igual o anterior a hoy.')
    if tipo not in TIPOS_SALDOS:
        fecha_corte = None
    huella = sha256(contenido).hexdigest()
    anterior = MigracionEmpresa.objects.filter(empresa=empresa, tipo=tipo, huella=huella).first()
    if anterior:
        return anterior, False
    encabezados, filas = leer_archivo(nombre, contenido)
    return MigracionEmpresa.objects.get_or_create(
        empresa=empresa, tipo=tipo, huella=huella,
        defaults={
            'creado_por': usuario, 'archivo': nombre[:255], 'fecha_corte': fecha_corte,
            'encabezados': encabezados, 'filas': filas, 'cantidad': len(filas),
            'mapeo': detectar_mapeo(tipo, encabezados),
        },
    )


def valores_fila(lote, fila):
    valores = {campo.clave: fila['valores'][lote.mapeo[campo.clave]] if campo.clave in lote.mapeo else ''
               for campo in CAMPOS[lote.tipo]}
    valores.update(lote.correcciones.get(str(fila['numero']), {}))
    return valores


def _identidad(valor):
    return valor.strip().casefold()


def _catalogo_por_documento(modelo, campo, empresa):
    registros = {}
    for objeto in modelo.objects.filter(empresa=empresa).order_by('pk'):
        clave = _identidad(getattr(objeto, campo))
        registros[clave] = None if clave in registros else objeto
    return registros


def _importe(valor, etiqueta, *, obligatorio=True):
    # Con coma se espera la notación colombiana. Con punto único y hasta dos
    # decimales se acepta también la notación de Excel/CSV sin separadores.
    s = valor.strip()
    if not s:
        if obligatorio:
            raise ValueError(f'{etiqueta}: indica un valor.')
        return CERO
    if ',' in s:
        if not re.fullmatch(r'[+-]?(?:\d{1,3}(?:\.\d{3})+|\d+),\d{1,2}', s):
            raise ValueError(f'{etiqueta}: usa un importe como 250000,00.')
        s = s.replace('.', '').replace(',', '.')
    else:
        if re.fullmatch(r'[+-]?\d{1,3}(?:\.\d{3})+', s):
            s = s.replace('.', '')
    try:
        return forms.DecimalField(min_value=0, max_digits=14, decimal_places=2).clean(s)
    except ValidationError as exc:
        raise ValueError(f'{etiqueta}: {exc.messages[0]}') from exc


def _fecha(valor, etiqueta):
    try:
        return forms.DateField(input_formats=['%Y-%m-%d', '%d/%m/%Y']).clean(valor.strip())
    except ValidationError as exc:
        raise ValueError(f'{etiqueta}: usa AAAA-MM-DD o DD/MM/AAAA.') from exc


def _datos_catalogo(lote, valores, existente):
    modelo, columnas, identificador, disponible, comerciales = CATALOGOS[lote.tipo]
    instancia = existente or modelo(empresa=lote.empresa)
    datos = {}
    for clave in columnas:
        valor = valores[clave]
        if not valor.strip():
            continue
        if clave == 'direccion':
            valor = normalizar_direccion_colombiana(valor)
        elif clave == 'tipo_identificacion':
            llave = clave_encabezado(valor)
            valor = TIPOS_DOCUMENTO.get(llave, llave)
        elif clave == 'tipo_persona':
            valor = clave_encabezado(valor).removeprefix('persona_')
        elif clave == 'estado':
            valor = valor.strip().lower()
        elif clave not in SIN_NORMALIZAR:
            valor = normalizar_texto(valor)
        campo = modelo._meta.get_field(clave)
        try:
            datos[clave] = campo.clean(valor, instancia)
        except ValidationError as exc:
            raise ValueError(f'{campo.verbose_name}: {exc.messages[0]}') from exc
    if lote.tipo == T.CLIENTES:
        tipo = datos.get('tipo_identificacion', instancia.tipo_identificacion)
        persona = datos.get('tipo_persona', instancia.tipo_persona)
        if tipo == TipoIdentificacion.NIT and 'tipo_persona' not in datos and not existente:
            persona = datos['tipo_persona'] = TipoPersona.JURIDICA
        if valores[identificador] == CODIGO_CLIENTE_MOSTRADOR:
            raise ValueError('El documento está reservado para Cliente Mostrador.')
        if persona == TipoPersona.JURIDICA and datos.get('apellido'):
            raise ValueError('Para una persona jurídica, escribe la razón social en Nombre y deja Apellido vacío.')
        if persona == TipoPersona.JURIDICA:
            datos['apellido'] = ''
    operativos = {}
    for clave in comerciales:
        if not valores[clave].strip():
            continue
        if clave == 'condicion_pago_dias':
            try:
                operativos[clave] = forms.IntegerField(min_value=0, max_value=2147483647).clean(valores[clave])
            except ValidationError as exc:
                raise ValueError('El plazo comercial debe ser un número entero de días.') from exc
        else:
            operativos[clave] = _importe(valores[clave], 'Cupo de crédito')
    return {'datos': datos, 'operativos': operativos, 'existente': existente}


def _facturas_existentes(lote):
    claves = set()
    if lote.tipo == T.COBRAR:
        prefijo = InvoiceSettings.objects.filter(company__empresa=lote.empresa).values_list(
            'prefijo_facturacion', flat=True,
        ).first() or ''
        ventas = Sale.objects.filter(empresa=lote.empresa).exclude(estado=Sale.Estado.ANULADA)
        for doc, externo, numero, pk in ventas.values_list('cliente__documento', 'documento_apertura', 'invoice_number', 'pk'):
            referencias = (externo,) if externo else (f'{numero:06d}', str(numero), f'{prefijo}-{numero:06d}') if numero else (f'V-{pk:05d}',)
            claves.update((_identidad(doc), _identidad(ref)) for ref in referencias)
    else:
        compras = Compra.objects.filter(empresa=lote.empresa).exclude(estado=Compra.Estado.ANULADA)
        claves.update((_identidad(nit), _identidad(factura)) for nit, factura in compras.values_list(
            'proveedor__nit', 'numero_factura_proveedor',
        ) if factura)
    return claves


def _llave(tipo, valores):
    if tipo in CATALOGOS:
        return _identidad(valores[CATALOGOS[tipo][2]])
    if tipo in (T.COBRAR, T.PAGAR):
        return (_identidad(valores['tercero']), _identidad(valores['factura']))
    return _identidad(valores['cuenta'])


def _validar_saldo(lote, valores, llave, datos_contexto):
    catalogo, ocupadas = datos_contexto
    if llave in ocupadas:
        raise ValueError('Este documento o saldo de apertura ya está registrado.')
    clave = llave[0] if lote.tipo in (T.COBRAR, T.PAGAR) else llave
    objeto = catalogo.get(clave)
    if objeto is None:
        raise ValueError('El tercero o la cuenta no existe, es ambiguo o no está disponible en esta empresa.')
    if lote.tipo in (T.COBRAR, T.PAGAR):
        if len(valores['factura']) > 50:
            raise ValueError('La factura o documento puede tener máximo 50 caracteres.')
        emision = _fecha(valores['emision'], 'Fecha de emisión')
        vence = _fecha(valores['vencimiento'], 'Fecha de vencimiento')
        if emision > lote.fecha_corte or vence < emision:
            raise ValueError('La emisión debe ser anterior o igual al corte y el vencimiento no puede precederla.')
        saldo = _importe(valores['saldo'], 'Saldo pendiente')
        if saldo <= 0:
            raise ValueError('El saldo pendiente debe ser mayor a cero.')
        return {'tercero': objeto, 'factura': valores['factura'], 'emision': emision, 'vence': vence, 'saldo': saldo}
    if lote.tipo == T.TESORERIA:
        saldo = _importe(valores['saldo'], 'Saldo inicial')
        if saldo <= 0:
            raise ValueError('El saldo inicial debe ser mayor a cero.')
        return {'metodo': objeto, 'saldo': saldo, 'concepto': normalizar_texto(valores['concepto'])}
    debe = _importe(valores['debito'], 'Débito', obligatorio=False)
    haber = _importe(valores['credito'], 'Crédito', obligatorio=False)
    if bool(debe) == bool(haber):
        raise ValueError('Registra un importe positivo en débito o en crédito.')
    return {'cuenta': objeto.pk, 'debito': debe, 'credito': haber, 'descripcion': normalizar_texto(valores['concepto'])}


def _contexto(lote):
    if lote.tipo in CATALOGOS:
        modelo, _, campo, _, _ = CATALOGOS[lote.tipo]
        return _catalogo_por_documento(modelo, campo, lote.empresa), set()
    if lote.tipo in (T.COBRAR, T.PAGAR):
        modelo, campo = (Client, 'documento') if lote.tipo == T.COBRAR else (Proveedor, 'nit')
        objetos = _catalogo_por_documento(modelo, campo, lote.empresa)
        if lote.tipo == T.COBRAR:
            objetos.pop(_identidad(CODIGO_CLIENTE_MOSTRADOR), None)
        return objetos, _facturas_existentes(lote)
    if lote.tipo == T.TESORERIA:
        metodos = PaymentMethod.objects.filter(company__empresa=lote.empresa, activo=True, afecta_caja=False).exclude(
            codigo__in=('efectivo', 'credito', 'plan_separe', 'saldo-favor'),
        )
        ocupadas = MovimientoMetodoPago.objects.filter(metodo__company__empresa=lote.empresa).filter(
            _movimientos_que_impiden_apertura(lote.fecha_corte),
        ).values_list('metodo__codigo', flat=True)
        return {_identidad(m.codigo): m for m in metodos}, {_identidad(codigo) for codigo in ocupadas}
    cuentas = CuentaContable.objects.filter(empresa=lote.empresa, activa=True, acepta_movimiento=True)
    return {_identidad(c.codigo): c for c in cuentas}, set()


def _movimientos_que_impiden_apertura(corte):
    from django.db.models import Q
    return Q(origen=MovimientoMetodoPago.Origen.APERTURA) | Q(fecha__lte=corte)


def validar_lote(lote):
    filas = []
    contexto = _contexto(lote)
    excluidas = set(lote.excluidas)
    repetidas = Counter()
    preparadas = [(fila, valores_fila(lote, fila)) for fila in lote.filas]
    for fila, valores in preparadas:
        if fila['numero'] not in excluidas:
            repetidas[_llave(lote.tipo, valores)] += 1
    for fila, valores in preparadas:
        numero = fila['numero']
        registro = {'numero': numero, 'valores': valores, 'estado': 'listo', 'mensaje': '', 'datos': {}}
        filas.append(registro)
        if numero in excluidas:
            registro.update(estado='excluido', mensaje='Excluido durante la revisión.')
            continue
        try:
            faltan = [campo.etiqueta for campo in CAMPOS[lote.tipo] if campo.obligatorio and not valores[campo.clave].strip()]
            if faltan:
                raise ValueError('Campos obligatorios: ' + ', '.join(faltan) + '.')
            llave = _llave(lote.tipo, valores)
            if repetidas[llave] > 1:
                raise ValueError('Identificador duplicado en el archivo. Corrige o excluye las filas repetidas.')
            if lote.tipo in CATALOGOS:
                objetos = contexto[0]
                if llave in objetos and objetos[llave] is None:
                    raise ValueError('El identificador coincide con varios registros de la empresa.')
                existente = objetos.get(llave)
                registro['datos'] = _datos_catalogo(lote, valores, existente)
                registro['valores'] = {**valores, **registro['datos']['datos'], **registro['datos']['operativos']}
                if existente:
                    registro.update(estado='advertencia', mensaje='Ya existe. Solo se actualizará si lo autorizas.')
            else:
                registro['datos'] = _validar_saldo(lote, valores, llave, contexto)
        except ValueError as exc:
            registro.update(estado='error', mensaje=str(exc))
    conteos = {e: sum(f['estado'] == e for f in filas) for e in ('listo', 'advertencia', 'error', 'excluido')}
    errores_lote = []
    resumen = {}
    if lote.tipo == T.CONTABILIDAD:
        validas = [f['datos'] for f in filas if f['estado'] == 'listo']
        debe = sum((d['debito'] for d in validas), CERO)
        haber = sum((d['credito'] for d in validas), CERO)
        resumen = {'debito': debe, 'credito': haber}
        if debe != haber or debe <= 0:
            errores_lote.append('El asiento de apertura requiere débitos y créditos iguales y mayores a cero.')
        if AsientoContable.objects.filter(empresa=lote.empresa, tipo=TipoAsiento.APERTURA).exclude(
            estado=EstadoAsiento.ANULADO,
        ).exists():
            errores_lote.append('La empresa ya tiene un asiento de apertura vigente.')
    return filas, conteos, errores_lote, resumen


def _guardar_catalogo(lote, usuario, preparado):
    modelo, _, _, _, _ = CATALOGOS[lote.tipo]
    existente = preparado['existente']
    objeto = existente or modelo(empresa=lote.empresa)
    for campo, valor in preparado['datos'].items():
        setattr(objeto, campo, valor)
    if lote.tipo == T.PROVEEDORES:
        if not existente:
            objeto.creado_por = usuario
        objeto.modificado_por = usuario
    objeto.save()
    relacionado = objeto.para_empresa(lote.empresa)
    for campo, valor in preparado['operativos'].items():
        setattr(relacionado, campo, valor)
    if preparado['operativos']:
        relacionado.save(update_fields=list(preparado['operativos']))
    return objeto.pk


def _momento(emision):
    return timezone.make_aware(datetime.combine(emision, time.min))


def _guardar_saldo(lote, usuario, datos):
    empresa = lote.empresa
    if lote.tipo == T.COBRAR:
        saldo = datos['saldo']
        venta = Sale.objects.create(
            empresa=empresa, cliente=datos['tercero'], estado=Sale.Estado.APERTURA, metodo_pago=Sale.MetodoPago.CREDITO,
            documento_apertura=datos['factura'], subtotal=saldo, total=saldo, iva_porcentaje=0,
            observaciones=f'Saldo de apertura · Migración #{lote.pk}',
        )
        momento = _momento(datos['emision'])
        Sale.objects.filter(pk=venta.pk).update(fecha=momento)
        credito = Credito.objects.create(
            empresa=empresa, venta=venta, cliente=datos['tercero'], tipo=Credito.Tipo.CREDITO,
            valor_total=saldo, saldo_pendiente=saldo, fecha_vencimiento=datos['vence'], creado_por=usuario,
        )
        Credito.objects.filter(pk=credito.pk).update(fecha_creacion=momento)
        _ajustar_saldo_cliente(credito.cliente, empresa, saldo)
        _registrar_movimiento(credito, 'creacion', saldo, usuario, f'Saldo inicial · {datos["factura"]}', saldo)
        return credito.pk
    if lote.tipo == T.PAGAR:
        saldo = datos['saldo']
        compra = Compra.objects.create(
            empresa=empresa, proveedor=datos['tercero'], estado=Compra.Estado.APERTURA, forma_pago=Compra.FormaPago.CREDITO,
            numero_factura_proveedor=datos['factura'], subtotal=saldo, total=saldo, iva_porcentaje=0,
            creado_por=usuario, observaciones=f'Saldo de apertura · Migración #{lote.pk}',
        )
        Compra.objects.filter(pk=compra.pk).update(fecha=_momento(datos['emision']))
        cuenta = CuentaPorPagar.objects.create(
            compra=compra, fecha_vencimiento=datos['vence'], valor_total=saldo, saldo_pendiente=saldo,
        )
        CuentaPorPagar.objects.filter(pk=cuenta.pk).update(fecha_creacion=_momento(datos['emision']))
        return cuenta.pk
    return tesoreria.registrar(
        datos['metodo'], MovimientoMetodoPago.Tipo.INGRESO, datos['saldo'],
        datos['concepto'] or f'Saldo de apertura · Migración #{lote.pk}', fecha=lote.fecha_corte,
        origen=MovimientoMetodoPago.Origen.APERTURA, usuario=usuario,
    ).pk


@transaction.atomic
def confirmar_lote(lote_id, empresa, usuario, *, actualizar=False):
    Empresa.objects.select_for_update().get(pk=empresa.pk)
    lote = MigracionEmpresa.objects.select_for_update().get(pk=lote_id, empresa=empresa)
    if lote.estado == MigracionEmpresa.Estado.IMPORTADA:
        return lote, False
    filas, conteos, errores_lote, _ = validar_lote(lote)
    if errores_lote or conteos['error']:
        raise ValueError('Corrige o excluye las filas con errores antes de confirmar. ' + ' '.join(errores_lote))
    seleccionadas = [f for f in filas if f['estado'] == 'listo' or (actualizar and f['estado'] == 'advertencia')]
    if not seleccionadas:
        raise ValueError('No hay registros seleccionados para importar.')
    asiento = None
    if lote.tipo == T.CONTABILIDAD:
        asiento = crear_asiento(
            empresa, usuario, fecha=lote.fecha_corte, concepto='Saldos iniciales de apertura',
            lineas=[f['datos'] for f in seleccionadas], tipo=TipoAsiento.APERTURA,
            origen_modelo='company.MigracionEmpresa', origen_id=lote.pk, referencia=f'MIG-{lote.pk}',
        )
    resultado = []
    for fila in filas:
        estado, mensaje = fila['estado'], fila['mensaje']
        referencia = None
        if estado == 'listo' or (estado == 'advertencia' and actualizar):
            if lote.tipo in CATALOGOS:
                referencia = _guardar_catalogo(lote, usuario, fila['datos'])
            elif asiento:
                referencia = asiento.pk
            else:
                referencia = _guardar_saldo(lote, usuario, fila['datos'])
            estado = 'actualizado' if estado == 'advertencia' else 'importado'
            mensaje = ''
        elif estado == 'advertencia':
            estado = 'omitido'
            mensaje = 'Registro existente sin autorización de actualización.'
        resultado.append({'numero': fila['numero'], 'estado': estado, 'mensaje': mensaje, 'referencia': referencia})
    lote.estado = MigracionEmpresa.Estado.IMPORTADA
    lote.confirmado = timezone.now()
    lote.confirmado_por = usuario
    lote.resultado = {'filas': resultado, 'conteos': dict(Counter(f['estado'] for f in resultado)),
                      'asiento': asiento.pk if asiento else None}
    # Conserva el resultado, sin duplicar datos personales de la base operativa.
    lote.filas = []
    lote.correcciones = {}
    lote.save(update_fields=['estado', 'confirmado', 'confirmado_por', 'resultado', 'filas', 'correcciones'])
    return lote, True

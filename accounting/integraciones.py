"""Registro contable por eventos operativos, sin cambiar los libros de origen."""

from collections import defaultdict
from decimal import Decimal

from django.apps import apps
from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_save
from django.utils import timezone

from core.modulos import asientos_automaticos_habilitados

from .models import AsientoContable, ConfiguracionContable, CuentaContable, EstadoAsiento, IntegracionContable, OrigenAsiento
from .services_movimientos import registrar_asiento_desde_origen

CERO = Decimal('0')
CENTAVO = Decimal('0.01')
CUENTAS = {
    'gastos': 'Gastos operativos',
    'nomina': 'Gastos de nómina',
    'deducciones_nomina': 'Deducciones de nómina por pagar',
    'anticipos_nomina': 'Anticipos a empleados',
    'saldo_favor': 'Saldos a favor de clientes',
    'intereses_creditos': 'Ingresos financieros por intereses y mora',
    'puente_caja': 'Contrapartida de movimientos manuales de caja',
    'puente_bancos': 'Contrapartida de movimientos manuales de bancos',
    'traslados': 'Puente de traslados entre métodos de pago',
}
DOCUMENTOS_INGRESOS_EGRESOS = ('ingresos_egresos.IngresoCliente', 'ingresos_egresos.Gasto')
FUENTES = (
    'sales.Sale', 'ingresos_egresos.IngresoCliente', 'ingresos_egresos.Gasto',
    'sales.HistorialVenta', 'sales.NotaVenta',
    'creditos.AbonoCredito', 'creditos.MovimientoCredito', 'cashregister.CashMovement', 'company.MovimientoMetodoPago',
)


def _ubicacion(fuente, registro):
    if fuente in ('creditos.AbonoCredito', 'creditos.MovimientoCredito'):
        return registro.credito.empresa_id, timezone.localdate(registro.fecha)
    if fuente == 'cashregister.CashMovement':
        return registro.sesion.empresa_id, registro.sesion.business_date or timezone.localdate(registro.fecha_hora)
    if fuente == 'company.MovimientoMetodoPago':
        return registro.metodo.company.empresa_id, registro.fecha
    fecha = timezone.localdate(registro.fecha) if fuente in ('sales.Sale', 'sales.HistorialVenta', 'sales.NotaVenta') else registro.fecha
    return registro.empresa_id, fecha


def _capturar(sender, instance, created, raw=False, using='default', **kwargs):
    if raw or using != 'default':
        return
    fuente = sender._meta.label
    if fuente == 'sales.SalePayment':
        return _capturar(type(instance.venta), instance.venta, True, using=using)
    if fuente == 'sales.Sale' and instance.estado not in ('completada', 'anulada'):
        return
    if fuente == 'sales.HistorialVenta' and instance.accion != 'cambio_pago':
        return
    if fuente in ('sales.HistorialVenta', 'sales.NotaVenta', 'creditos.AbonoCredito',
                   'cashregister.CashMovement', 'company.MovimientoMetodoPago') and not created:
        return
    if fuente == 'creditos.MovimientoCredito' and (not created or instance.tipo not in ('plan', 'mora', 'anulacion')):
        return
    if fuente == 'cashregister.CashMovement' and instance.origen != 'manual':
        return
    if fuente == 'company.MovimientoMetodoPago' and instance.origen not in ('manual', 'traslado'):
        return

    empresa_id, fecha = _ubicacion(fuente, instance)
    reversa = getattr(instance, 'estado', '') in ('anulado', 'anulada')
    if reversa and getattr(instance, 'fecha_anulacion', None):
        fecha = timezone.localdate(instance.fecha_anulacion)
    if fuente in DOCUMENTOS_INGRESOS_EGRESOS:
        if not created and not reversa:
            return
        if reversa and not IntegracionContable.objects.filter(
            empresa_id=empresa_id, fuente=fuente, origen_id=instance.pk, reversa=False,
        ).exists():
            return
        cfg = ConfiguracionContable.objects.filter(empresa_id=empresa_id).first()
        if cfg and cfg.inicio_integraciones and fecha < cfg.inicio_integraciones:
            return
        empresa = instance.empresa
    else:
        cfg = ConfiguracionContable.objects.select_related('empresa').filter(
            empresa_id=empresa_id, inicio_integraciones__lte=fecha,
        ).first()
        if not cfg:
            return
        empresa = cfg.empresa
    if not asientos_automaticos_habilitados(empresa):
        return
    pendiente, _ = IntegracionContable.objects.get_or_create(
        empresa_id=empresa_id, fuente=fuente, origen_id=instance.pk, reversa=reversa,
    )
    if not pendiente.procesada:
        transaction.on_commit(lambda pk=pendiente.pk: procesar(pk), using=using, robust=True)


def conectar():
    for fuente in (*FUENTES, 'sales.SalePayment'):
        post_save.connect(_capturar, sender=fuente, dispatch_uid=f'accounting.evento.{fuente}')


def _liquidez(cfg, metodo):
    if metodo.codigo in ('saldo-favor', 'saldo_favor'):
        return cfg.cuentas_integraciones.get('saldo_favor')
    if metodo.afecta_caja or metodo.codigo in ('efectivo', 'caja-mayor'):
        return cfg.cuenta_caja_id
    return cfg.cuentas_integraciones.get(f'metodo_{metodo.pk}') or cfg.cuenta_banco_id


def _lineas(destinos):
    saldos = defaultdict(Decimal)
    for cuenta, valor, etiqueta in destinos:
        if not valor:
            continue
        if not cuenta:
            raise ValueError(f'Falta parametrizar la cuenta de {etiqueta}.')
        saldos[cuenta] += valor
    if saldos and not any(saldos.values()):
        raise ValueError('Las contrapartidas quedaron asignadas a la misma cuenta.')
    return [
        {'cuenta': cuenta, 'debito': max(valor, CERO), 'credito': max(-valor, CERO)}
        for cuenta, valor in saldos.items() if valor
    ]


def _pagos_historicos(empresa, datos):
    Metodo = apps.get_model('company', 'PaymentMethod')
    for pago in datos.get('pagos', []):
        nombre = pago['metodo']
        metodos = list(Metodo.objects.filter(company__empresa=empresa, nombre=nombre)[:2])
        if len(metodos) != 1:
            raise ValueError(f'No se puede identificar de forma única el método histórico «{nombre}».')
        yield metodos[0], Decimal(pago['valor'])


def _destino_venta(cfg, metodo):
    if metodo.codigo in ('credito', 'plan_separe', 'plan-separe'):
        return cfg.cuenta_clientes_id
    return metodo.cuenta_convenio_id if metodo.es_convenio else _liquidez(cfg, metodo)


def _venta(cfg, venta):
    cambio = venta.historial.filter(accion='cambio_pago').order_by('fecha', 'id').first()
    if cambio:
        pagos = list(_pagos_historicos(venta.empresa, cambio.anterior))
        partidas = [(_destino_venta(cfg, metodo), valor, metodo.nombre) for metodo, valor in pagos]
    else:
        partidas = [
            (p.cuenta_convenio_id or _destino_venta(cfg, p.metodo_pago), p.valor, p.metodo_pago.nombre)
            for p in venta.pagos.select_related('metodo_pago')
        ]
    if sum((valor for _, valor, _ in partidas), CERO) != venta.total:
        raise ValueError('La venta aún no tiene todos sus pagos registrados.')
    partidas.extend([
        (cfg.cuenta_ingresos_ventas_id, -(venta.total - venta.iva_valor), 'ingresos por ventas'),
        (cfg.cuenta_iva_generado_id, -venta.iva_valor, 'IVA generado'),
    ])
    costo = sum((it.precio_compra * it.cantidad for it in venta.items.filter(movio_inventario=True)), CERO).quantize(CENTAVO)
    partidas.extend([
        (cfg.cuenta_costo_ventas_id, costo, 'costo de ventas'),
        (cfg.cuenta_inventario_compras_id, -costo, 'inventario'),
    ])
    return _lineas(partidas), venta.vendedor, f'Venta {venta.numero}'


def _cambio_pago(cfg, cambio):
    if not IntegracionContable.objects.filter(
        empresa=cambio.empresa, fuente='sales.Sale', origen_id=cambio.venta_id, reversa=False, asiento__isnull=False,
    ).exists():
        raise ValueError('El cambio de pago requiere revisar el asiento original de la venta.')
    ajustes = defaultdict(Decimal)
    for datos, signo in ((cambio.anterior, -1), (cambio.nuevo, 1)):
        for metodo, valor in _pagos_historicos(cambio.empresa, datos):
            cuenta = _destino_venta(cfg, metodo)
            if not cuenta:
                raise ValueError(f'Falta parametrizar la cuenta de «{metodo.nombre}».')
            ajustes[cuenta] += signo * valor
    partidas = _lineas([(cuenta, valor, 'forma de pago') for cuenta, valor in ajustes.items() if valor])
    return partidas, cambio.usuario, f'Cambio de forma de pago de {cambio.venta.numero}'


def _nota_venta(cfg, nota):
    if nota.tipo == 'debito':
        raise ValueError('La nota débito requiere registrar su desglose contable manualmente.')
    items = list(nota.items.select_related('item_venta'))
    if not items:
        raise ValueError('La nota crédito requiere revisar sus partidas y el IVA.')
    iva = sum((
        item.subtotal - (item.subtotal / (1 + item.item_venta.iva_porcentaje / 100)).quantize(CENTAVO)
        for item in items
    ), CERO)
    if not 0 <= iva <= nota.valor:
        raise ValueError('El IVA reconocido de la nota excede el total. Revisa su desglose.')
    costo = sum((i.cantidad * i.item_venta.precio_compra for i in items
                 if nota.reingresa_stock and i.item_venta.movio_inventario), CERO).quantize(CENTAVO)
    return _lineas([
        (cfg.cuenta_ingresos_ventas_id, nota.valor - iva, 'devoluciones de ventas'),
        (cfg.cuenta_iva_generado_id, iva, 'IVA de la devolución'),
        (cfg.cuenta_clientes_id, -nota.valor_a_cartera, 'cuentas por cobrar'),
        (_liquidez(cfg, nota.metodo_pago) if nota.metodo_pago_id else None,
         -(nota.valor - nota.valor_a_cartera), 'reembolso al cliente'),
        (cfg.cuenta_inventario_compras_id, costo, 'inventario devuelto'),
        (cfg.cuenta_costo_ventas_id, -costo, 'reversión del costo de venta'),
    ]), nota.usuario, nota.numero


def _ingreso(cfg, ingreso):
    destinos = [
        (_liquidez(cfg, ingreso.metodo_pago), ingreso.valor, ingreso.metodo_pago.nombre),
        (cfg.cuenta_clientes_id, -ingreso.valor_aplicado, 'cuentas por cobrar'),
        (cfg.cuentas_integraciones.get('saldo_favor'), -ingreso.valor_saldo_favor, 'saldo a favor'),
    ]
    return _lineas(destinos), ingreso.registrado_por, f'Ingreso {ingreso.numero}'


def _gasto(cfg, gasto):
    extra = cfg.cuentas_integraciones
    liquidacion = getattr(gasto, 'liquidacion_nomina', None)
    if liquidacion:
        if liquidacion.neto_pagar != gasto.valor:
            raise ValueError('El valor pagado no coincide con la liquidación de nómina.')
        destinos = [
            (extra.get('nomina'), liquidacion.total_devengado, 'gasto de nómina'),
            (extra.get('deducciones_nomina'), -(liquidacion.total_deducciones - liquidacion.total_anticipos), 'deducciones de nómina'),
            (extra.get('anticipos_nomina'), -liquidacion.total_anticipos, 'anticipos de nómina'),
        ]
    else:
        destino = 'anticipos_nomina' if gasto.tipo_gasto_nomina in ('anticipo', 'adelanto') else 'gastos'
        destinos = [(extra.get(destino), gasto.valor, CUENTAS[destino])]
    destinos.append((_liquidez(cfg, gasto.metodo_pago), -gasto.valor, gasto.metodo_pago.nombre))
    return _lineas(destinos), gasto.registrado_por, f'Gasto {gasto.numero}'


def _abono(cfg, abono):
    Aplicacion = apps.get_model('ingresos_egresos', 'AplicacionIngreso')
    if Aplicacion.objects.filter(Q(abono=abono) | Q(abono_reverso=abono)).exists():
        return [], abono.registrado_por, ''
    destinos = [
        (_liquidez(cfg, abono.metodo_pago), abono.valor, abono.metodo_pago.nombre),
        (cfg.cuenta_clientes_id, -abono.valor, 'cuentas por cobrar'),
    ]
    return _lineas(destinos), abono.registrado_por, f'Abono de crédito #{abono.credito_id}'


def _cargo_credito(cfg, movimiento):
    credito = movimiento.credito
    concepto = f'{movimiento.get_tipo_display()} del crédito #{credito.pk}'
    if movimiento.tipo == 'anulacion':
        ids = credito.movimientos.filter(tipo__in=('plan', 'mora')).values('pk')
        cargos = list(IntegracionContable.objects.filter(
            empresa=credito.empresa, fuente='creditos.MovimientoCredito', origen_id__in=ids,
        ))
        if any(not cargo.procesada for cargo in cargos):
            raise ValueError('Primero deben contabilizarse los cargos pendientes del crédito.')
        asientos = AsientoContable.objects.filter(
            empresa=credito.empresa, origen_modelo='creditos.MovimientoCredito',
            origen_id__in=[cargo.origen_id for cargo in cargos],
        ).prefetch_related('lineas')
        partidas = _lineas([
            (ln.cuenta_id, ln.credito - ln.debito, 'reverso de cargos')
            for asiento in asientos for ln in asiento.lineas.all()
        ])
    else:
        partidas = _lineas([
            (cfg.cuenta_clientes_id, movimiento.valor, 'cuentas por cobrar'),
            (cfg.cuentas_integraciones.get('intereses_creditos'), -movimiento.valor, 'intereses y mora'),
        ])
    return partidas, movimiento.usuario, concepto


def _tesoreria(cfg, movimiento, caja):
    campo = 'caja' if caja else 'metodo'
    for modelo in ('IngresoCliente', 'Gasto'):
        Documento = apps.get_model('ingresos_egresos', modelo)
        if Documento.objects.filter(Q(**{f'movimiento_{campo}': movimiento}) | Q(**{f'reverso_{campo}': movimiento})).exists():
            return [], movimiento.usuario, ''
    if caja and apps.get_model('creditos', 'AbonoCredito').objects.filter(movimiento_caja=movimiento).exists():
        return [], movimiento.usuario, ''
    if not caja:
        from re import fullmatch

        nota = fullmatch(r'(?:Cobro|Devolución) (NC|ND)-(\d+) \(.+\)', movimiento.concepto)
        if nota:
            tipo = 'credito' if nota[1] == 'NC' else 'debito'
            NotaVenta = apps.get_model('sales', 'NotaVenta')
            if NotaVenta.objects.filter(empresa=cfg.empresa, tipo=tipo, consecutivo=int(nota[2]),
                                        metodo_pago=movimiento.metodo).exists():
                return [], movimiento.usuario, ''
    campo_abono = 'movimiento_caja' if caja else 'movimiento_tesoreria'
    if apps.get_model('purchases', 'AbonoCuentaPorPagar').objects.filter(**{campo_abono: movimiento}).exists():
        return [], movimiento.usuario, ''
    if caja:
        cuenta = cfg.cuenta_caja_id
        contrapartida = 'puente_caja'
        suma = movimiento.tipo in movimiento.TIPOS_QUE_SUMAN
    else:
        cuenta = _liquidez(cfg, movimiento.metodo)
        contrapartida = 'traslados' if movimiento.origen == 'traslado' else 'puente_bancos'
        suma = movimiento.tipo == 'ingreso'
    valor = movimiento.valor if suma else -movimiento.valor
    return _lineas([
        (cuenta, valor, 'liquidez'),
        (cfg.cuentas_integraciones.get(contrapartida), -valor, CUENTAS[contrapartida]),
    ]), movimiento.usuario, movimiento.concepto


def _partidas(cfg, fuente, registro):
    if fuente == 'sales.Sale':
        return _venta(cfg, registro)
    if fuente == 'sales.HistorialVenta':
        return _cambio_pago(cfg, registro)
    if fuente == 'sales.NotaVenta':
        return _nota_venta(cfg, registro)
    if fuente == 'ingresos_egresos.IngresoCliente':
        return _ingreso(cfg, registro)
    if fuente == 'ingresos_egresos.Gasto':
        return _gasto(cfg, registro)
    if fuente == 'creditos.AbonoCredito':
        return _abono(cfg, registro)
    if fuente == 'creditos.MovimientoCredito':
        return _cargo_credito(cfg, registro)
    return _tesoreria(cfg, registro, fuente == 'cashregister.CashMovement')


ORIGENES = {
    'sales.Sale': OrigenAsiento.VENTA,
    'sales.HistorialVenta': OrigenAsiento.VENTA,
    'sales.NotaVenta': OrigenAsiento.VENTA,
    'ingresos_egresos.IngresoCliente': OrigenAsiento.INGRESO,
    'ingresos_egresos.Gasto': OrigenAsiento.GASTO,
    'creditos.AbonoCredito': OrigenAsiento.INGRESO,
    'creditos.MovimientoCredito': OrigenAsiento.INGRESO,
    'cashregister.CashMovement': OrigenAsiento.TESORERIA,
    'company.MovimientoMetodoPago': OrigenAsiento.TESORERIA,
}


def procesar(pk):
    try:
        with transaction.atomic():
            evento = IntegracionContable.objects.select_related('empresa').get(pk=pk)
            type(evento.empresa).objects.select_for_update().get(pk=evento.empresa_id)
            evento.refresh_from_db()
            if evento.procesada or not asientos_automaticos_habilitados(evento.empresa):
                return
            cfg = ConfiguracionContable.objects.get(empresa=evento.empresa)
            fuente = evento.fuente
            registro = apps.get_model(fuente).objects.get(pk=evento.origen_id)
            empresa_id, fecha = _ubicacion(fuente, registro)
            if empresa_id != evento.empresa_id:
                raise ValueError('El documento no pertenece a la empresa.')
            origen_modelo = fuente
            origen = ORIGENES[fuente]
            if evento.reversa:
                original = IntegracionContable.objects.filter(
                    empresa=evento.empresa, fuente=fuente, origen_id=evento.origen_id, reversa=False,
                ).select_related('asiento').first()
                asiento = original.asiento if original else None
                if not asiento:
                    if IntegracionContable.objects.filter(
                            empresa=evento.empresa, fuente=fuente, origen_id=evento.origen_id,
                            reversa=False, procesada=False).exists():
                        raise ValueError('Primero debe contabilizarse el documento original.')
                    if not IntegracionContable.objects.filter(
                            empresa=evento.empresa, fuente=fuente, origen_id=evento.origen_id,
                            reversa=False, procesada=True).exists():
                        raise ValueError('No existe un asiento original automático. Revisa la anulación manualmente.')
                    partidas = []
                else:
                    lineas = list(asiento.lineas.all())
                    if fuente == 'sales.Sale':
                        ajustes_ids = registro.historial.filter(accion='cambio_pago').values('pk')
                        if IntegracionContable.objects.filter(
                                empresa=evento.empresa, fuente='sales.HistorialVenta',
                                origen_id__in=ajustes_ids, procesada=False).exists():
                            raise ValueError('Primero contabiliza los cambios de forma de pago pendientes.')
                        ajustes = AsientoContable.objects.filter(
                            empresa=evento.empresa, integracion_operativa__fuente='sales.HistorialVenta',
                            integracion_operativa__origen_id__in=ajustes_ids,
                        ).prefetch_related('lineas')
                        lineas.extend(ln for ajuste in ajustes for ln in ajuste.lineas.all())
                    partidas = _lineas([(ln.cuenta_id, ln.credito - ln.debito, 'reverso') for ln in lineas])
                fecha = timezone.localdate(registro.fecha_anulacion) if registro.fecha_anulacion else timezone.localdate()
                origen_modelo += '.anulacion'
                concepto = f'Anulación {fuente} #{evento.origen_id}'
                usuario = registro.anulada_por if fuente == 'sales.Sale' else registro.anulado_por
            else:
                partidas, usuario, concepto = _partidas(cfg, fuente, registro)
                if fuente == 'ingresos_egresos.Gasto' and getattr(registro, 'liquidacion_nomina', None):
                    origen = OrigenAsiento.NOMINA
            if partidas:
                evento.asiento = registrar_asiento_desde_origen(
                    evento.empresa, usuario, origen=origen, origen_modelo=origen_modelo,
                    origen_id=evento.origen_id, fecha=fecha, concepto=concepto, lineas=partidas,
                    reversa=evento.reversa or (fuente == 'creditos.MovimientoCredito' and registro.tipo == 'anulacion'),
                )
            evento.procesada = True
            evento.error = ''
            evento.save(update_fields=['asiento', 'procesada', 'error'])
    except (ValueError, ObjectDoesNotExist) as exc:
        IntegracionContable.objects.filter(pk=pk, procesada=False).update(error=str(exc)[:1000])



@transaction.atomic
def guardar_parametros(empresa, entrada):
    from datetime import date
    from company.models import PaymentMethod

    type(empresa).objects.select_for_update().get(pk=empresa.pk)
    cfg = ConfiguracionContable.objects.select_for_update().get(empresa=empresa)
    inicio = entrada.get('inicio_integraciones', '')
    if inicio:
        inicio = date.fromisoformat(inicio)
    metodos = PaymentMethod.objects.filter(company__empresa=empresa)
    claves = (*CUENTAS, *(f'metodo_{metodo.pk}' for metodo in metodos))
    permitidas = {str(pk): pk for pk in CuentaContable.objects.filter(
        empresa=empresa, activa=True, acepta_movimiento=True,
    ).values_list('pk', flat=True)}
    cuentas = {}
    for clave in claves:
        pk = entrada.get(f'cc_{clave}')
        if pk:
            if pk not in permitidas:
                raise ValueError('Selecciona una cuenta auxiliar activa de esta empresa.')
            cuentas[clave] = permitidas[pk]
    cfg.inicio_integraciones = inicio or None
    cfg.cuentas_integraciones = cuentas
    cfg.save(update_fields=['inicio_integraciones', 'cuentas_integraciones', 'fecha_actualizacion'])



@transaction.atomic
def vincular_asiento_manual(empresa, evento_id, asiento_id):
    if not all(str(valor).isascii() and str(valor).isdigit() and len(str(valor)) < 19
               for valor in (evento_id, asiento_id)):
        raise ValueError('Indica números de registro válidos.')
    type(empresa).objects.select_for_update().get(pk=empresa.pk)
    evento = IntegracionContable.objects.select_for_update().filter(
        empresa=empresa, pk=evento_id, procesada=False,
    ).first()
    asiento = AsientoContable.objects.filter(
        empresa=empresa, numero=asiento_id, estado=EstadoAsiento.CONTABILIZADO,
        origen__in=(OrigenAsiento.MANUAL, OrigenAsiento.COMPROBANTE),
        integracion_operativa__isnull=True,
    ).first()
    if not evento or not asiento:
        raise ValueError('Selecciona un pendiente y un asiento manual contabilizado y sin vincular de esta empresa.')
    evento.asiento = asiento
    evento.procesada = True
    evento.error = ''
    evento.save(update_fields=['asiento', 'procesada', 'error'])

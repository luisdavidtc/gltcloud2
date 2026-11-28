from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import IntegrityError, transaction

from accounting.models import OrigenAsiento
from accounting.services_movimientos import registrar_asiento_desde_origen
from cashregister.daily import fecha_operacion
from company.migraciones_archivos import clave_encabezado, leer_archivo
from core.modulos import empresa_tiene_modulo

from .models import Activo, Categoria, Depreciacion, Evento, Metodo

CERO = Decimal('0.00')
CENTAVO = Decimal('0.01')
COLUMNAS = (
    'codigo', 'nombre', 'categoria', 'fecha_adquisicion', 'costo_original', 'vida_meses',
    'metodo', 'valor_residual', 'depreciacion_acumulada', 'valor_en_libros', 'fecha_inicio_erp',
    'serie', 'ubicacion', 'responsable',
)


def dinero(valor):
    return valor.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def sumar_meses(fecha, meses):
    anio, mes = divmod(fecha.year * 12 + fecha.month - 1 + meses, 12)
    mes += 1
    return date(anio, mes, min(fecha.day, monthrange(anio, mes)[1]))


def proporcion_vida(adquisicion, corte, vida_meses, metodo=Metodo.LINEAL):
    if corte <= adquisicion:
        return CERO
    fin = sumar_meses(adquisicion, vida_meses)
    if corte >= fin:
        return Decimal(1)
    if metodo == Metodo.SUMA_DIGITOS:
        anios = (vida_meses + 11) // 12
        devengado = peso_total = CERO
        for tramo in range(anios):
            meses = min(12, vida_meses - tramo * 12)
            peso = Decimal((anios - tramo) * meses) / 12
            inicio = sumar_meses(adquisicion, tramo * 12)
            final = sumar_meses(adquisicion, tramo * 12 + meses)
            dias = max(0, (min(corte, final) - inicio).days)
            devengado += peso * Decimal(dias) / (final - inicio).days
            peso_total += peso
        return devengado / peso_total
    return min(Decimal('1'), Decimal((corte - adquisicion).days) / (fin - adquisicion).days)


def requiere_contabilidad(empresa):
    if not empresa_tiene_modulo(empresa, 'contabilidad'):
        raise ValueError('Activa Contabilidad para registrar operaciones de activos fijos.')


def asiento(activo, usuario, tipo, origen_id, fecha, lineas):
    requiere_contabilidad(activo.empresa)
    return registrar_asiento_desde_origen(
        activo.empresa, usuario, origen=OrigenAsiento.OTRO, origen_modelo=f'activos.{tipo}',
        origen_id=origen_id, fecha=fecha, concepto=f'{tipo} activo {activo.codigo}',
        referencia=activo.codigo, lineas=lineas,
    )


def validar_responsable(empresa, usuario):
    if usuario and (
        not usuario.is_active or not usuario.empresas_accesibles.filter(pk=empresa.pk).exists()
    ):
        raise ValueError('El responsable debe tener acceso vigente a esta empresa.')


def registrar_adquisicion(registro, costo):
    item = registro.item
    if not item.categoria_activo_id:
        return
    categoria = Categoria.objects.select_for_update().filter(
        pk=item.categoria_activo_id, empresa=registro.empresa,
    ).first()
    if categoria is None:
        raise ValueError('La categoría no pertenece a la empresa de la compra.')
    item.categoria_activo = categoria
    requiere_contabilidad(registro.empresa)
    if costo <= CERO:
        raise ValueError('El costo capitalizable de cada activo debe ser positivo.')
    if item.cantidad != 1:
        raise ValueError('Registra cada activo en una línea de cantidad 1 para identificarlo individualmente.')
    validar_responsable(registro.empresa, item.responsable_activo)
    try:
        with transaction.atomic():
            return Activo.objects.create(
                empresa=registro.empresa, compra_origen=registro, categoria=categoria,
                codigo=f'COMPRA-{item.pk}', nombre=item.producto.nombre[:180],
                serie=item.serie_activo.strip().upper(), ubicacion=item.ubicacion_activo,
                responsable=item.responsable_activo, fecha_adquisicion=registro.fecha_adquisicion,
                fecha_inicio=registro.fecha_adquisicion, costo=costo,
                residual=dinero(costo * categoria.porcentaje_residual / 100),
                metodo=categoria.metodo, vida_meses=categoria.vida_meses, registrado_por=registro.registrado_por,
            )
    except IntegrityError as error:
        raise ValueError('No se pudo registrar el activo. Verifica que su serie sea única.') from error


def _decimal(datos, campo, defecto=None):
    crudo = datos.get(campo, '')
    if not crudo and defecto is not None:
        return defecto
    try:
        valor = Decimal(crudo.replace(',', '.'))
        if not valor.is_finite() or not CERO <= valor < Decimal('1000000000000') or valor != dinero(valor):
            raise ValueError
        return valor
    except (InvalidOperation, ValueError):
        raise ValueError(f'{campo} debe ser un valor positivo o cero, con hasta dos decimales.') from None


def _fila(empresa, datos, categorias, responsables):
    codigo, nombre = datos['codigo'].upper(), datos['nombre']
    if not codigo or len(codigo) > 80 or not nombre or len(nombre) > 180:
        raise ValueError('Indica código y nombre válidos.')
    if codigo.startswith('COMPRA-'):
        raise ValueError('El prefijo COMPRA- se reserva a activos adquiridos en el ERP.')
    categoria = categorias.get(datos['categoria'].lower())
    if not categoria:
        raise ValueError('La categoría no existe en esta empresa.')
    adquisicion = date.fromisoformat(datos['fecha_adquisicion'])
    inicio = date.fromisoformat(datos['fecha_inicio_erp'])
    if not adquisicion <= inicio <= fecha_operacion(empresa):
        raise ValueError('La fecha inicial debe estar entre la adquisición y la fecha actual.')
    costo = _decimal(datos, 'costo_original')
    residual = _decimal(datos, 'valor_residual', dinero(costo * categoria.porcentaje_residual / 100))
    metodo = clave_encabezado(datos['metodo']) or categoria.metodo
    if metodo not in Metodo.values:
        raise ValueError('Método admitido: lineal, suma_digitos o no_depreciable.')
    vida = int(datos['vida_meses'] or categoria.vida_meses)
    if not CERO < costo or residual > costo or not 1 <= vida <= 1200:
        raise ValueError('Revisa el costo, valor residual y vida útil (entre 1 y 1200 meses).')
    prevista = (dinero((costo - residual) * proporcion_vida(adquisicion, inicio, vida, metodo))
                if metodo != Metodo.NO_DEPRECIABLE else CERO)
    acumulada = _decimal(datos, 'depreciacion_acumulada', prevista)
    if acumulada > costo - residual or (metodo == Metodo.NO_DEPRECIABLE and acumulada):
        raise ValueError('La depreciación acumulada supera el importe depreciable o el método no la admite.')
    if datos.get('valor_en_libros') and _decimal(datos, 'valor_en_libros') != costo - acumulada:
        raise ValueError('El valor en libros debe ser costo original menos depreciación acumulada.')
    serie, ubicacion = datos.get('serie', '').upper(), datos.get('ubicacion', '')
    if len(serie) > 100 or len(ubicacion) > 150:
        raise ValueError('La serie o ubicación supera la longitud permitida.')
    nombre_responsable = datos.get('responsable', '')
    responsable = responsables.get(nombre_responsable.casefold())
    if nombre_responsable and not responsable:
        raise ValueError('El usuario responsable no existe.')
    validar_responsable(empresa, responsable)
    return dict(codigo=codigo, nombre=nombre, categoria=categoria, fecha_adquisicion=adquisicion,
                fecha_inicio=inicio, costo=costo, residual=residual, metodo=metodo, vida_meses=vida,
                acumulada_inicial=acumulada, serie=serie, ubicacion=ubicacion, responsable=responsable)


@transaction.atomic
def importar(empresa, usuario, nombre, contenido):
    from django.contrib.auth import get_user_model
    requiere_contabilidad(empresa)
    type(empresa).objects.select_for_update().get(pk=empresa.pk)
    encabezados, filas = leer_archivo(nombre, contenido)
    claves = [clave_encabezado(valor) for valor in encabezados]
    requeridas = {'codigo', 'nombre', 'categoria', 'fecha_adquisicion', 'costo_original', 'fecha_inicio_erp'}
    if len(claves) != len(set(claves)) or not requeridas.issubset(claves):
        raise ValueError('Usa los encabezados de la plantilla y verifica que no estén repetidos.')
    datos_filas = [(fila['numero'], dict(zip(claves, fila['valores']))) for fila in filas]
    nombres = {datos.get('responsable', '').strip() for _, datos in datos_filas} - {''}
    responsables = {u.username.casefold(): u for u in get_user_model().objects.filter(username__in=nombres)}
    categorias = {c.codigo: c for c in Categoria.objects.filter(empresa=empresa)}
    existentes = {a.codigo: a for a in Activo.objects.filter(empresa=empresa)}
    series = {a.serie for a in existentes.values() if a.serie}
    usados = set()
    nuevos = []
    omitidos = 0
    for numero, datos in datos_filas:
        try:
            fila = _fila(empresa, {campo: datos.get(campo, '').strip() for campo in COLUMNAS}, categorias, responsables)
            codigo, serie = fila['codigo'], fila['serie']
            if codigo in usados:
                raise ValueError('Código repetido en el archivo.')
            usados.add(codigo)
            if anterior := existentes.get(codigo):
                if anterior.compra_origen_id or any(getattr(anterior, k) != v for k, v in fila.items()
                                                    if k not in ('ubicacion', 'responsable')):
                    raise ValueError('El código ya existe con datos distintos.')
                omitidos += 1
                continue
            if serie and serie in series:
                raise ValueError('El número de serie ya está registrado.')
            if serie:
                series.add(serie)
            nuevos.append(fila)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f'Fila {numero}: {exc}') from exc

    for fila in nuevos:
        activo = Activo.objects.create(empresa=empresa, registrado_por=usuario, **fila)
        cat = activo.categoria
        valor_en_libros = activo.costo - activo.acumulada_inicial
        asiento(activo, usuario, 'apertura', activo.pk, activo.fecha_inicio, [
            {'cuenta': cat.cuenta_activo_id, 'debito': activo.costo},
            {'cuenta': cat.cuenta_acumulada_id, 'credito': activo.acumulada_inicial},
            {'cuenta': cat.cuenta_apertura_id, 'credito': valor_en_libros},
        ])
    return len(nuevos), omitidos


def importe_periodo(activo, fecha):
    if activo.metodo == Metodo.NO_DEPRECIABLE or fecha <= activo.fecha_inicio:
        return CERO
    base = activo.costo - activo.residual - activo.acumulada_inicial
    if base <= 0:
        return CERO
    inicio = proporcion_vida(activo.fecha_adquisicion, activo.fecha_inicio, activo.vida_meses, activo.metodo)
    corte = proporcion_vida(activo.fecha_adquisicion, fecha, activo.vida_meses, activo.metodo)
    objetivo = dinero(base * ((corte - inicio) / (1 - inicio) if inicio < 1 else 1))
    contabilizado = activo.depreciacion_acumulada - activo.acumulada_inicial
    return max(CERO, objetivo - contabilizado)


def siguiente_corte(activo):
    anterior = next((d for d in activo.depreciaciones.all() if d.asiento_id), None)
    if activo.metodo == Metodo.NO_DEPRECIABLE or activo.totalmente_depreciado:
        return None
    base = anterior.fecha + timedelta(days=1) if anterior else activo.fecha_inicio
    if base.day == monthrange(base.year, base.month)[1] and not anterior:
        base += timedelta(days=1)
    limite = max(base, sumar_meses(activo.fecha_adquisicion, activo.vida_meses)) + timedelta(days=31)
    while base <= limite:
        corte = base.replace(day=monthrange(base.year, base.month)[1])
        if importe_periodo(activo, corte):
            return corte
        base = corte + timedelta(days=1)
    return None


@transaction.atomic
def proponer(empresa, pk, fecha):
    activo = Activo.objects.select_for_update().get(empresa=empresa, pk=pk)
    if fecha > fecha_operacion(empresa) or fecha.day != monthrange(fecha.year, fecha.month)[1]:
        raise ValueError('Indica el último día de un mes que ya terminó o termina hoy.')
    if activo.fecha_baja or activo.compra_anulada:
        raise ValueError('El activo ya no está en uso.')
    siguiente = siguiente_corte(activo)
    if siguiente != fecha:
        raise ValueError(f'El siguiente corte pendiente es {siguiente:%d/%m/%Y}.' if siguiente else
                         'El activo no tiene depreciación pendiente.')
    importe = importe_periodo(activo, fecha)
    if not importe:
        raise ValueError('El activo no tiene depreciación pendiente en ese corte.')
    depreciacion, _ = Depreciacion.objects.update_or_create(
        activo=activo, fecha=fecha, defaults={'importe': importe},
    )
    return depreciacion


@transaction.atomic
def aprobar(empresa, usuario, activo_pk, depreciacion_pk, *, automatica=False):
    activo = Activo.objects.select_for_update().get(empresa=empresa, pk=activo_pk)
    fila = activo.depreciaciones.get(pk=depreciacion_pk)
    if fila.asiento_id:
        return fila
    if automatica and not Categoria.objects.select_for_update().get(pk=activo.categoria_id).contabilizar_automaticamente:
        raise ValueError('La categoría requiere aprobación manual.')
    if activo.fecha_baja or activo.compra_anulada or activo.depreciaciones.filter(
        asiento__isnull=False, fecha__gte=fila.fecha,
    ).exists():
        raise ValueError('Ya no se puede contabilizar este borrador.')
    if siguiente_corte(activo) != fila.fecha or fila.importe != importe_periodo(activo, fila.fecha):
        raise ValueError('El saldo cambió. Vuelve a calcular la propuesta antes de aprobarla.')
    cat = activo.categoria
    fila.asiento = asiento(activo, usuario, 'depreciacion', fila.pk, fila.fecha, [
        {'cuenta': cat.cuenta_depreciacion_id, 'debito': fila.importe},
        {'cuenta': cat.cuenta_acumulada_id, 'credito': fila.importe},
    ])
    fila.aprobada_por = usuario
    fila.save(update_fields=['asiento', 'aprobada_por'])
    return fila


@transaction.atomic
def baja(empresa, usuario, pk, fecha, detalle):
    activo = Activo.objects.select_for_update().get(empresa=empresa, pk=pk)
    if activo.compra_anulada or activo.fecha_baja:
        raise ValueError('El activo ya está retirado.')
    if not activo.fecha_inicio <= fecha <= fecha_operacion(empresa):
        raise ValueError('Fecha de baja fuera del rango de operación.')
    if activo.depreciaciones.filter(asiento__isnull=False, fecha__gt=fecha).exists():
        raise ValueError('La baja no puede preceder una depreciación ya contabilizada.')
    if importe_periodo(activo, fecha):
        if fecha.day == monthrange(fecha.year, fecha.month)[1]:
            raise ValueError('Contabiliza la depreciación del activo hasta la fecha de baja.')
        corte = siguiente_corte(activo)
        if corte and corte < fecha:
            raise ValueError('Contabiliza primero los meses cerrados pendientes de depreciación.')
    if activo.compra_origen_id:
        from accounting.models import AsientoContable, EstadoAsiento
        if not AsientoContable.objects.filter(
            empresa=empresa, origen_modelo='purchases.Compra', origen_id=activo.compra_origen.item.compra_id,
            estado=EstadoAsiento.CONTABILIZADO,
        ).exists():
            raise ValueError('La compra debe tener su asiento contabilizado antes de dar de baja el activo.')
    evento = Evento.objects.create(activo=activo, tipo=Evento.Tipo.BAJA, fecha=fecha, detalle=detalle, usuario=usuario)
    cat = activo.categoria
    acumulada = activo.depreciacion_acumulada
    parcial = importe_periodo(activo, fecha)
    if parcial:
        depreciacion, _ = Depreciacion.objects.update_or_create(activo=activo, fecha=fecha, defaults={'importe': parcial})
        depreciacion.asiento = asiento(activo, usuario, 'depreciacion', depreciacion.pk, fecha, [
            {'cuenta': cat.cuenta_depreciacion_id, 'debito': parcial},
            {'cuenta': cat.cuenta_acumulada_id, 'credito': parcial},
        ])
        depreciacion.aprobada_por = usuario
        depreciacion.save(update_fields=['asiento', 'aprobada_por'])
        acumulada += parcial
    evento.asiento = asiento(activo, usuario, 'baja', evento.pk, fecha, [
        {'cuenta': cat.cuenta_activo_id, 'credito': activo.costo},
        {'cuenta': cat.cuenta_acumulada_id, 'debito': acumulada},
        {'cuenta': cat.cuenta_baja_id, 'debito': activo.costo - acumulada},
    ])
    evento.save(update_fields=['asiento'])
    activo.fecha_baja = fecha
    activo.save(update_fields=['fecha_baja'])


def preparar_pendientes(empresa, hasta):
    activos = Activo.objects.filter(empresa=empresa, fecha_baja__isnull=True, compra_anulada=False).exclude(
        metodo=Metodo.NO_DEPRECIABLE,
    ).prefetch_related('depreciaciones')
    creados = 0
    for activo in activos.iterator(chunk_size=200):
        corte = siguiente_corte(activo)
        if corte and corte <= hasta:
            try:
                proponer(empresa, activo.pk, corte)
            except ValueError:
                # Otro operador pudo contabilizar el corte después de leer el activo.
                activo = Activo.objects.get(pk=activo.pk, empresa=empresa)
                if not activo.fecha_baja and not activo.compra_anulada and siguiente_corte(activo) == corte:
                    raise
            else:
                creados += 1
    return creados

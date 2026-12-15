"""
Servicios de Bodegas: administración, existencias por bodega y traslados.

Regla de oro (evita duplicar stock): el total por producto sigue en
`ProductoEmpresa.stock` y `ExistenciaBodega` lo reparte entre las bodegas:

    suma(ExistenciaBodega.stock del producto en la empresa) == ProductoEmpresa.stock

- Todos los flujos que ya existían (compras, ventas, anulaciones, traslados
  entre sucursales, conteo, tienda, edición de producto) cambian el total y
  llaman a `inventory.services.registrar_movimiento*`, que a su vez llama a
  `aplicar_delta` aquí: las entradas van a la bodega principal (o a la
  elegida) y las salidas salen primero de la principal y, si no alcanza, de
  las demás. Nada de eso cambia para quien ya usaba el sistema.
- `conciliar_producto` autocorrige cualquier descuadre heredado (productos
  creados con stock inicial, datos anteriores a las bodegas) asignándolo a
  la bodega principal.
- Ninguna operación deja una existencia negativa (`PositiveIntegerField` +
  validación previa) ni toca datos de otra empresa.
"""

from decimal import Decimal

from .cantidades import cantidad_decimal

from django.db import transaction
from django.db.models import F, OuterRef, Subquery, Sum
from django.db.models.functions import Coalesce

from .models import Bodega, ExistenciaBodega, MovimientoInventario, ProductoEmpresa, TrasladoBodega


# ---------------------------------------------------------------------------
# Administración de bodegas
# ---------------------------------------------------------------------------

def principal_de(empresa, usuario=None):
    """Bodega principal de la empresa; la crea (o designa una) si no existe."""
    b = Bodega.objects.filter(empresa=empresa, es_principal=True).first()
    if b is not None:
        return b
    with transaction.atomic():
        b = Bodega.objects.filter(empresa=empresa, es_principal=True).first()
        if b is not None:
            return b
        candidata = Bodega.objects.filter(empresa=empresa, activa=True).order_by('id').first()
        if candidata is not None:
            candidata.es_principal = True
            candidata.save(update_fields=['es_principal', 'actualizada'])
            return candidata
        nombre, n = 'Bodega principal', 1
        while Bodega.objects.filter(empresa=empresa, nombre__iexact=nombre).exists():
            n += 1
            nombre = f'Bodega principal {n}'
        return Bodega.objects.create(
            empresa=empresa, codigo=_codigo_libre(empresa, 'PRINCIPAL'), nombre=nombre,
            es_principal=True, creada_por=usuario,
        )


def _codigo_libre(empresa, base):
    codigo, n = base, 1
    while Bodega.objects.filter(empresa=empresa, codigo__iexact=codigo).exists():
        n += 1
        codigo = f'{base}-{n}'
    return codigo[:20]


def _validar_datos(empresa, codigo, nombre, excluir=None):
    nombre = (nombre or '').strip()
    codigo = (codigo or '').strip().upper()
    if not nombre:
        raise ValueError('El nombre de la bodega es obligatorio.')
    qs = Bodega.objects.filter(empresa=empresa)
    if excluir is not None:
        qs = qs.exclude(pk=excluir.pk)
    if qs.filter(nombre__iexact=nombre).exists():
        raise ValueError(f'Ya existe una bodega llamada "{nombre}" en esta empresa.')
    if codigo and qs.filter(codigo__iexact=codigo).exists():
        raise ValueError(f'Ya existe una bodega con el código "{codigo}" en esta empresa.')
    if len(codigo) > 20:
        raise ValueError('El código no puede pasar de 20 caracteres.')
    return codigo, nombre


def crear_bodega(empresa, usuario, nombre, *, codigo='', direccion='', observaciones='', es_principal=False):
    codigo, nombre = _validar_datos(empresa, codigo, nombre)
    with transaction.atomic():
        existe_principal = principal_de_existente(empresa) is not None
        b = Bodega.objects.create(
            empresa=empresa, codigo=codigo or _codigo_libre(empresa, f'B-{Bodega.objects.filter(empresa=empresa).count() + 1:02d}'),
            nombre=nombre, direccion=(direccion or '').strip(), observaciones=(observaciones or '').strip(),
            es_principal=False, creada_por=usuario,
        )
        if es_principal or not existe_principal:
            establecer_principal(b)
        return b


def principal_de_existente(empresa):
    return Bodega.objects.filter(empresa=empresa, es_principal=True).first()


def editar_bodega(bodega, *, nombre, codigo='', direccion='', observaciones=''):
    codigo, nombre = _validar_datos(bodega.empresa, codigo or bodega.codigo, nombre, excluir=bodega)
    bodega.nombre, bodega.codigo = nombre, codigo
    bodega.direccion = (direccion or '').strip()
    bodega.observaciones = (observaciones or '').strip()
    bodega.save(update_fields=['nombre', 'codigo', 'direccion', 'observaciones', 'actualizada'])
    return bodega


def establecer_principal(bodega):
    """Marca `bodega` como la principal de su empresa (una sola por empresa).
    Solo cambia a dónde van las entradas por defecto: no mueve existencias."""
    if not bodega.activa:
        raise ValueError('Una bodega desactivada no puede ser la principal.')
    with transaction.atomic():
        Bodega.objects.filter(empresa=bodega.empresa, es_principal=True).exclude(pk=bodega.pk).update(es_principal=False)
        if not bodega.es_principal:
            bodega.es_principal = True
            bodega.save(update_fields=['es_principal', 'actualizada'])
    return bodega


def unidades_en_bodega(bodega):
    return ExistenciaBodega.objects.filter(bodega=bodega).aggregate(t=Coalesce(Sum('stock'), Decimal('0')))['t']


def desactivar_bodega(bodega):
    """Solo si no es la principal y está vacía (trasladar el stock antes)."""
    if not bodega.activa:
        return bodega
    if bodega.es_principal:
        raise ValueError('No se puede desactivar la bodega principal: designa otra como principal primero.')
    unidades = unidades_en_bodega(bodega)
    if unidades:
        raise ValueError(
            f'La bodega aún tiene {unidades} unidad(es): trasládalas a otra bodega antes de desactivarla.')
    bodega.activa = False
    bodega.save(update_fields=['activa', 'actualizada'])
    return bodega


def reactivar_bodega(bodega):
    if not bodega.activa:
        bodega.activa = True
        bodega.save(update_fields=['activa', 'actualizada'])
    return bodega


def asignar_producto(bodega, producto):
    """Asigna un producto de la empresa a la bodega (existencia en 0)."""
    if not bodega.activa:
        raise ValueError('La bodega está desactivada.')
    if not ProductoEmpresa.objects.filter(empresa=bodega.empresa, producto=producto, activo=True).exists():
        raise ValueError('El producto no está habilitado en esta empresa.')
    fila, creada = ExistenciaBodega.objects.get_or_create(
        bodega=bodega, producto=producto, defaults={'empresa': bodega.empresa, 'stock': 0})
    return fila, creada


def quitar_producto(bodega, producto):
    """Quita la asignación; solo si la bodega no tiene unidades de ese producto."""
    fila = ExistenciaBodega.objects.filter(bodega=bodega, producto=producto).first()
    if fila is None:
        return False
    if fila.stock:
        raise ValueError(f'No se puede quitar: la bodega tiene {fila.stock} unidad(es) de este producto.')
    fila.delete()
    return True


# ---------------------------------------------------------------------------
# Existencias: cuadratura y reparto
# ---------------------------------------------------------------------------

def stock_en_bodega(bodega, producto):
    f = ExistenciaBodega.objects.filter(bodega=bodega, producto=producto).first()
    return f.stock if f else 0


def _fila(filas, empresa, bodega, producto):
    f = filas.get(bodega.pk)
    if f is None:
        f = ExistenciaBodega.objects.create(empresa=empresa, bodega=bodega, producto=producto, stock=0)
        f.bodega = bodega
        filas[bodega.pk] = f
    return f


def conciliar_producto(empresa, producto, total):
    """Deja la suma de existencias por bodega igual a `total` (el stock total
    del producto en la empresa). La diferencia —si la hay— se asigna a la
    bodega principal (si sobra se descuenta de ella y luego de las demás).
    Devuelve `{bodega_id: ExistenciaBodega}` (filas bloqueadas para escribir)."""
    principal = principal_de(empresa)
    filas = {
        f.bodega_id: f for f in ExistenciaBodega.objects.select_for_update()
        .select_related('bodega').filter(empresa=empresa, producto=producto)
    }
    diff = Decimal(total) - sum(f.stock for f in filas.values())
    if diff > 0:
        f = _fila(filas, empresa, principal, producto)
        f.stock += diff
        f.save(update_fields=['stock', 'actualizado'])
    elif diff < 0:
        sobra = -diff
        orden = sorted(filas.values(), key=lambda f: (f.bodega_id != principal.pk, -f.stock, f.bodega_id))
        for f in orden:
            tomar = min(max(f.stock, 0), sobra)
            if tomar:
                f.stock -= tomar
                f.save(update_fields=['stock', 'actualizado'])
                sobra -= tomar
            if not sobra:
                break
    return filas


def conciliar_empresa(empresa):
    """Cuadra todos los productos de la empresa (barato si ya cuadran)."""
    principal_de(empresa)
    suma = (ExistenciaBodega.objects.filter(empresa=OuterRef('empresa'), producto=OuterRef('producto'))
            .values('producto').annotate(s=Sum('stock')).values('s'))
    descuadrados = (ProductoEmpresa.objects.filter(empresa=empresa)
                    .annotate(suma=Coalesce(Subquery(suma), Decimal('0'))).exclude(suma=F('stock'))
                    .select_related('producto'))
    with transaction.atomic():
        for pe in descuadrados:
            conciliar_producto(empresa, pe.producto, pe.stock)


def aplicar_delta(empresa, producto, delta, total_anterior, *, bodega=None, estricta=False, permitir_negativo=False):
    """Reparte un cambio de stock `delta` (con signo) entre las bodegas y lo
    aplica. `total_anterior` es el stock total ANTES del cambio.

    - delta > 0: entra a `bodega` (si está activa) o a la principal.
    - delta < 0: sale de `bodega` si se indica, luego de la principal y luego
      de las demás (de más a menos stock). Con `estricta=True` solo sale de
      `bodega` y falla si no alcanza.

    Devuelve `[(bodega, parte, stock_bodega_antes, stock_bodega_despues)]`."""
    filas = conciliar_producto(empresa, producto, total_anterior)
    principal = principal_de(empresa)
    if bodega is not None and bodega.empresa_id != empresa.pk:
        raise ValueError('La bodega no pertenece a esta empresa.')

    if permitir_negativo and delta < 0:
        if bodega is None or not bodega.activa or not estricta:
            raise ValueError('El consumo con faltantes requiere una bodega activa y explícita.')
        partes = [(bodega, delta)]
    elif delta > 0:
        if bodega is not None and not bodega.activa and estricta:
            raise ValueError(f'La bodega "{bodega.nombre}" está desactivada: elige otra para la entrada.')
        destino = bodega if (bodega is not None and bodega.activa) else principal
        partes = [(destino, delta)]
    else:
        restante = -delta
        orden = []
        if bodega is not None:
            orden.append(bodega)
        if not estricta:
            if principal not in orden:
                orden.append(principal)
            otras = [f.bodega for f in sorted(filas.values(), key=lambda f: (-f.stock, f.bodega_id))
                     if f.bodega_id not in {b.pk for b in orden}]
            orden += otras
        partes = []
        for b in orden:
            f = filas.get(b.pk)
            tomar = min(max(f.stock, 0) if f else 0, restante)
            if tomar:
                partes.append((b, -tomar))
                restante -= tomar
            if not restante:
                break
        if restante:
            if estricta and bodega is not None:
                raise ValueError(
                    f'Stock insuficiente en la bodega "{bodega.nombre}": hay '
                    f'{filas[bodega.pk].stock if bodega.pk in filas else 0} unidad(es).')
            raise ValueError('Las existencias por bodega no alcanzan para este movimiento.')

    resultado = []
    for b, parte in partes:
        f = _fila(filas, empresa, b, producto)
        antes = f.stock
        f.stock = antes + parte
        f.save(update_fields=['stock', 'actualizado'])
        resultado.append((b, parte, antes, f.stock))
    return resultado


# ---------------------------------------------------------------------------
# Traslado entre bodegas de la misma empresa
# ---------------------------------------------------------------------------

def _siguiente_numero_traslado(empresa):
    from .consecutivos import asignar_numero

    return asignar_numero(empresa, 'traslado')


def trasladar_entre_bodegas(empresa, usuario, producto, origen, destino, cantidad, *,
                            observaciones='', referencia=''):
    """Mueve `cantidad` unidades de `producto` de la bodega `origen` a `destino`
    (ambas activas y de `empresa`). El stock total de la empresa no cambia.
    Deja un documento (TB-00001) y dos movimientos (salida y entrada) en el
    historial. Devuelve `(traslado, creado)`; con la misma `referencia` no se
    repite (doble clic). `ValueError` si algo no cuadra, sin dejar nada a medias."""
    cantidad = cantidad_decimal(cantidad, producto.unidad_medida)
    if cantidad <= 0:
        raise ValueError('La cantidad debe ser mayor que cero.')
    if origen.pk == destino.pk:
        raise ValueError('La bodega de origen y la de destino deben ser distintas.')
    for b in (origen, destino):
        if b.empresa_id != empresa.pk:
            raise ValueError('Las bodegas deben pertenecer a la empresa activa.')
        if not b.activa:
            raise ValueError(f'La bodega "{b.nombre}" está desactivada.')
    referencia = (referencia or '').strip()[:40]

    with transaction.atomic():
        if referencia:
            previo = TrasladoBodega.objects.filter(empresa=empresa, referencia=referencia).first()
            if previo is not None:
                return previo, False
        pe = (ProductoEmpresa.objects.select_for_update().select_related('producto', 'empresa')
              .filter(empresa=empresa, producto=producto, activo=True).first())
        if pe is None:
            raise ValueError('El producto no está habilitado (o está archivado) en esta empresa.')
        filas = conciliar_producto(empresa, producto, pe.stock)
        fo = filas.get(origen.pk)
        disponible = fo.stock if fo else 0
        if disponible < cantidad:
            raise ValueError(
                f'Stock insuficiente en la bodega "{origen.nombre}": hay {disponible} unidad(es) de '
                f'"{producto.nombre}" y se intentaron trasladar {cantidad}.')
        fo.stock -= cantidad
        fo.save(update_fields=['stock', 'actualizado'])
        fd = _fila(filas, empresa, destino, producto)
        antes_d = fd.stock
        fd.stock += cantidad
        fd.save(update_fields=['stock', 'actualizado'])

        t = TrasladoBodega.objects.create(
            empresa=empresa, numero=_siguiente_numero_traslado(empresa), producto=producto,
            origen=origen, destino=destino, cantidad=cantidad,
            observaciones=(observaciones or '').strip(), usuario=usuario, referencia=referencia,
        )
        costo = pe.costo_promedio or Decimal('0')
        comunes = dict(empresa=empresa, producto=producto, origen=MovimientoInventario.Origen.TRASLADO_BODEGA,
                       stock_anterior=pe.stock, stock_posterior=pe.stock, costo_unitario=costo,
                       documento=t.codigo, usuario=usuario, costo_promedio_posterior=costo)
        MovimientoInventario.objects.create(
            bodega=origen, bodega_stock_anterior=disponible, bodega_stock_posterior=disponible - cantidad,
            cantidad=-cantidad, detalle=f'Traslado a {destino.nombre}', clave=f'tbod:{t.pk}:salida', **comunes)
        MovimientoInventario.objects.create(
            bodega=destino, bodega_stock_anterior=antes_d, bodega_stock_posterior=antes_d + cantidad,
            cantidad=cantidad, detalle=f'Traslado desde {origen.nombre}', clave=f'tbod:{t.pk}:entrada', **comunes)
        return t, True

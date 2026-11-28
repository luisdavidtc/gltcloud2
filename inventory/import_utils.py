"""
Importación masiva de inventario desde archivos Excel (.xlsx).

Flujo (ver `inventory/views.py::product_import`):
  1. El usuario descarga la plantilla (`product_import_template`), que
     tiene exactamente las columnas que este módulo espera.
  2. Sube el archivo lleno. `leer_archivo_importacion` valida encabezados,
     tipos de dato y duplicados **sin tocar la base de datos todavía** —
     devuelve una lista de filas ya validadas y una lista de errores
     (cada uno con el número de fila real del Excel).
  3. Si hay errores, no se importa nada (todo o nada) y se muestran todos
     los errores encontrados, para que el usuario corrija el archivo de
     una sola vez en vez de ir descubriendo errores de a uno.
  4. Si no hay errores, `aplicar_importacion` crea/actualiza los
     productos dentro de una única transacción (`transaction.atomic`):
     o se aplica completo, o no se aplica nada si algo falla a mitad de
     camino (ej. una restricción de base de datos que esta validación no
     haya anticipado).

Reutiliza `Product`/`Category` tal cual existen — no se agregó ningún
campo ni modelo nuevo para esto.
"""

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.db import transaction
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

from .models import Category, Product

# Encabezados de la plantilla, en el orden exacto que se espera al leer
# el archivo subido. `obligatoria` controla la validación de "columna
# requerida"; el resto es texto libre.
COLUMNAS = [
    {'clave': 'codigo', 'titulo': 'Código*', 'obligatoria': True},
    {'clave': 'nombre', 'titulo': 'Nombre*', 'obligatoria': True},
    {'clave': 'categoria', 'titulo': 'Categoría*', 'obligatoria': True},
    {'clave': 'precio_compra', 'titulo': 'Precio compra*', 'obligatoria': True},
    {'clave': 'precio_venta', 'titulo': 'Precio venta*', 'obligatoria': True},
    {'clave': 'stock', 'titulo': 'Stock*', 'obligatoria': True},
    {'clave': 'stock_minimo', 'titulo': 'Stock mínimo', 'obligatoria': False},
    {'clave': 'marca', 'titulo': 'Marca', 'obligatoria': False},
    {'clave': 'modelo', 'titulo': 'Modelo', 'obligatoria': False},
    {'clave': 'codigo_barras', 'titulo': 'Código de barras', 'obligatoria': False},
    {'clave': 'descripcion', 'titulo': 'Descripción', 'obligatoria': False},
]
TITULOS_ESPERADOS = [c['titulo'] for c in COLUMNAS]

FILA_EJEMPLO = [
    'P-1001', 'Cargador USB-C 20W', 'Accesorios', '15000', '35000', '25', '5',
    'Genérico', 'USB-C 20W', '7701234567890', 'Cargador rápido compatible con la mayoría de equipos.',
]


def generar_plantilla():
    """Genera el archivo .xlsx de plantilla (encabezados + una fila de
    ejemplo) usando openpyxl directamente. Es una plantilla propia (no
    reutiliza `core.excel.exportar_a_excel`) porque necesita resaltar las
    columnas obligatorias con un color, algo que la exportación genérica
    de listados no hace."""
    libro = Workbook()
    hoja = libro.active
    hoja.title = 'Productos'

    hoja.append(TITULOS_ESPERADOS)
    for celda in hoja[1]:
        celda.font = celda.font.copy(bold=True)

    hoja.append(FILA_EJEMPLO)
    for celda in hoja[2]:
        celda.font = celda.font.copy(italic=True, color='808080')

    for idx, titulo in enumerate(TITULOS_ESPERADOS, start=1):
        hoja.column_dimensions[get_column_letter(idx)].width = max(16, len(titulo) + 4)

    return libro


@dataclass
class FilaImportacion:
    numero_fila: int
    codigo: str = ''
    nombre: str = ''
    categoria_nombre: str = ''
    precio_compra: Decimal = None
    precio_venta: Decimal = None
    stock: int = None
    stock_minimo: int = 0
    marca: str = ''
    modelo: str = ''
    codigo_barras: str = ''
    descripcion: str = ''


@dataclass
class ResultadoLectura:
    filas: list = field(default_factory=list)
    errores: list = field(default_factory=list)  # [{'fila': N, 'mensaje': str}]
    error_encabezados: str = ''


def _texto(valor):
    return str(valor).strip() if valor is not None else ''


def _decimal_no_negativo(valor):
    """Convierte a Decimal validando que sea numérico y >= 0. Lanza
    ValueError con un mensaje legible si no lo es (para que la fila
    quede marcada con un error claro, no una excepción genérica)."""
    if valor is None or _texto(valor) == '':
        raise ValueError('está vacío')
    try:
        numero = Decimal(str(valor).replace(',', '.'))
    except (InvalidOperation, ValueError):
        raise ValueError(f'"{valor}" no es un número válido')
    if numero < 0:
        raise ValueError('no puede ser negativo')
    return numero


def _entero_no_negativo(valor):
    if valor is None or _texto(valor) == '':
        raise ValueError('está vacío')
    try:
        numero = int(Decimal(str(valor)))
    except (InvalidOperation, ValueError):
        raise ValueError(f'"{valor}" no es un número entero válido')
    if numero < 0:
        raise ValueError('no puede ser negativo')
    return numero


def leer_archivo_importacion(archivo):
    """Lee y valida el .xlsx subido. No toca la base de datos.

    Devuelve un `ResultadoLectura`:
    - Si `error_encabezados` no está vacío, el archivo no tiene las
      columnas esperadas (nombre, cantidad u orden distintos) y no se
      valida nada más — hay que corregir la plantilla primero.
    - Si no, `filas` trae las filas válidas ya convertidas a los tipos
      correctos, y `errores` trae cada problema encontrado con el número
      de fila real del Excel (para que el usuario lo ubique fácil).
    """
    resultado = ResultadoLectura()

    try:
        libro = load_workbook(archivo, data_only=True, read_only=True)
    except Exception:
        resultado.error_encabezados = (
            'No se pudo leer el archivo. Verifica que sea un Excel (.xlsx) válido, '
            'exportado con la plantilla de este sistema.'
        )
        return resultado

    hoja = libro.active
    filas_excel = hoja.iter_rows(values_only=True)

    try:
        encabezados = next(filas_excel)
    except StopIteration:
        resultado.error_encabezados = 'El archivo está vacío.'
        return resultado

    encabezados_normalizados = [_texto(c) for c in encabezados[:len(TITULOS_ESPERADOS)]]
    if encabezados_normalizados != TITULOS_ESPERADOS:
        resultado.error_encabezados = (
            'Las columnas del archivo no coinciden con la plantilla esperada. '
            'Descarga la plantilla nuevamente y no cambies el nombre, el orden ni '
            'la cantidad de columnas.'
        )
        return resultado

    codigos_en_archivo = {}  # codigo normalizado -> primera fila donde apareció

    for offset, valores in enumerate(filas_excel, start=2):
        if valores is None or all(v is None or _texto(v) == '' for v in valores):
            continue  # fila completamente vacía: se ignora, no es un error

        valores = list(valores) + [None] * (len(COLUMNAS) - len(valores))
        datos = dict(zip((c['clave'] for c in COLUMNAS), valores))
        errores_fila = []

        codigo = _texto(datos.get('codigo'))
        nombre = _texto(datos.get('nombre'))
        categoria_nombre = _texto(datos.get('categoria'))

        if not codigo:
            errores_fila.append('la columna "Código" está vacía')
        elif codigo.lower() in codigos_en_archivo:
            errores_fila.append(
                f'el código "{codigo}" está repetido en este mismo archivo '
                f'(también aparece en la fila {codigos_en_archivo[codigo.lower()]})'
            )
        else:
            codigos_en_archivo[codigo.lower()] = offset

        if not nombre:
            errores_fila.append('la columna "Nombre" está vacía')
        if not categoria_nombre:
            errores_fila.append('la columna "Categoría" está vacía')

        precio_compra = precio_venta = None
        try:
            precio_compra = _decimal_no_negativo(datos.get('precio_compra'))
        except ValueError as exc:
            errores_fila.append(f'"Precio compra" {exc}')
        try:
            precio_venta = _decimal_no_negativo(datos.get('precio_venta'))
        except ValueError as exc:
            errores_fila.append(f'"Precio venta" {exc}')

        stock = stock_minimo = None
        try:
            stock = _entero_no_negativo(datos.get('stock'))
        except ValueError as exc:
            errores_fila.append(f'"Stock" {exc}')
        stock_minimo_crudo = datos.get('stock_minimo')
        if stock_minimo_crudo is None or _texto(stock_minimo_crudo) == '':
            stock_minimo = 0
        else:
            try:
                stock_minimo = _entero_no_negativo(stock_minimo_crudo)
            except ValueError as exc:
                errores_fila.append(f'"Stock mínimo" {exc}')

        if errores_fila:
            resultado.errores.append({'fila': offset, 'mensaje': '; '.join(errores_fila)})
            continue

        resultado.filas.append(FilaImportacion(
            numero_fila=offset,
            codigo=codigo,
            nombre=nombre,
            categoria_nombre=categoria_nombre,
            precio_compra=precio_compra,
            precio_venta=precio_venta,
            stock=stock,
            stock_minimo=stock_minimo,
            marca=_texto(datos.get('marca')),
            modelo=_texto(datos.get('modelo')),
            codigo_barras=_texto(datos.get('codigo_barras')),
            descripcion=_texto(datos.get('descripcion')),
        ))

    return resultado


@transaction.atomic
def aplicar_importacion(filas, empresa, usuario=None):
    """Crea o actualiza productos a partir de las filas ya validadas por
    `leer_archivo_importacion`, dentro de una única transacción: si algo
    falla a mitad de camino, no queda ningún cambio a medias.

    "Evitar duplicados": el código es único por empresa (`Product.Meta.unique_together`);
    si ya existe un producto con ese código en esta empresa, se actualiza
    en vez de crear uno nuevo — nunca se crean dos productos con el mismo
    código.

    Guarda de integridad multiempresa: esta función es la ÚNICA que
    escribe en la base de datos durante la importación, y las dos únicas
    líneas que crean filas (`Category.objects.create` y
    `Product.objects.create`, más abajo) siempre reciben `empresa=empresa`
    explícito — nunca se arma un dict de "defaults" que pueda omitirlo por
    accidente. Como refuerzo adicional, se valida `empresa` al entrar: si
    llegara `None` (no debería, `product_import` ya lo valida antes de
    llamar a esta función), se aborta con un error claro en vez de dejar
    que Postgres/SQLite lo rechace más abajo con un IntegrityError críptico.

    Fase N (ver `inventory.models.ProductoEmpresa`): `precio_compra`,
    `precio_venta`, `stock` y `stock_minimo` NO se guardan en `Product`
    -esos campos quedaron ahí solo como legado, ya no los lee ninguna
    pantalla- sino en el `ProductoEmpresa` de la empresa que importa,
    igual que hace el formulario manual de producto
    (`inventory.views.product_create`/`product_update`). Antes de este
    ajuste, la carga masiva sí escribía esos 4 campos en `Product`
    directamente: el producto quedaba creado con nombre/código
    correctos, pero el stock y el precio de venta no se veían en el POS
    ni en ninguna otra pantalla, porque todas leen `ProductoEmpresa`.

    Devuelve un resumen: {'creados': N, 'actualizados': N, 'categorias_creadas': N}.
    """
    if empresa is None:
        raise ValueError(
            'No se pudo determinar la empresa actual: no hay ninguna Empresa '
            'creada en el sistema todavía. No se importó ningún producto.'
        )

    creados = actualizados = 0
    nuevos_en_esta_carga = set()
    categorias_creadas = 0
    cache_categorias = {}

    for fila in filas:
        clave_categoria = fila.categoria_nombre.strip().upper()
        categoria = cache_categorias.get(clave_categoria)
        if categoria is None:
            categoria, creada = Category.obtener_o_crear(empresa, fila.categoria_nombre.strip())
            categorias_creadas += int(creada)
            cache_categorias[clave_categoria] = categoria

        datos_producto = {
            'nombre': fila.nombre,
            'categoria': categoria,
            'marca': fila.marca,
            'modelo': fila.modelo,
            'codigo_barras': fila.codigo_barras,
            'descripcion': fila.descripcion,
        }

        producto = Product.objects.filter(empresa=empresa, codigo__iexact=fila.codigo).first()
        if producto:
            for campo, valor in datos_producto.items():
                setattr(producto, campo, valor)
            producto.save()
            actualizados += 1
        else:
            producto = Product.objects.create(empresa=empresa, codigo=fila.codigo, **datos_producto)
            nuevos_en_esta_carga.add(producto)
            creados += 1

        # Stock y precios: van en ProductoEmpresa (Fase N), no en Product.
        pe = producto.para_empresa(empresa)
        stock_previo = pe.stock
        era_nuevo = producto in nuevos_en_esta_carga
        pe.stock = fila.stock
        pe.stock_minimo = fila.stock_minimo
        pe.precio_compra = fila.precio_compra
        pe.precio_venta = fila.precio_venta
        pe.costo_promedio = fila.precio_compra
        pe.save()
        # Un producto recién creado nace con su stock inicial (sin movimiento,
        # igual que al crearlo a mano); si ya existía y su stock cambia, queda
        # registrado en el historial.
        if not era_nuevo:
            from . import services as inventory_services
            inventory_services.registrar_movimiento_pe(
                pe, pe.stock - stock_previo, 'producto', usuario=usuario,
                detalle='Stock modificado por carga masiva',
            )

    return {'creados': creados, 'actualizados': actualizados, 'categorias_creadas': categorias_creadas}

from collections import defaultdict
from decimal import Decimal, ROUND_FLOOR

from django import forms
from django.urls import reverse

from inventory.models import ProductoEmpresa, UnidadMedida

from .models import FichaInsumo
from .recetas import ultimas_versiones

PESTANAS = (
    ('', 'Todas', ()),
    ('cocteles', 'Cócteles', ('coctel', 'cocktail')),
    ('platos', 'Platos', ('plato',)),
    ('entradas', 'Entradas', ('entrada',)),
    ('bebidas', 'Bebidas', ('bebida',)),
)
ESTADOS = (('', 'Todos'), ('ok', 'Stock OK'), ('bajo', 'Bajo stock'), ('agotado', 'Sin stock'))


def normalizar(valor):
    from unicodedata import combining, normalize

    return ''.join(letra for letra in normalize('NFKD', str(valor).casefold()) if not combining(letra))


class FiltrosRecetas(forms.Form):
    q = forms.CharField(required=False, max_length=120, label='Buscar', widget=forms.TextInput(
        attrs={'class': 'form-control', 'type': 'search', 'placeholder': 'Receta, insumo o producto…'},
    ))
    categoria = forms.ChoiceField(required=False, label='Categoría')
    estado = forms.ChoiceField(required=False, label='Estado', choices=ESTADOS)
    local = forms.ChoiceField(required=False, label='Local')

    def __init__(self, datos, empresa, categorias):
        super().__init__(datos)
        self.fields['categoria'].choices = [('', 'Todas'), *categorias.items()]
        self.fields['local'].choices = [(str(empresa.pk), empresa.nombre_comercial)]
        self.fields['local'].initial = str(empresa.pk)
        for campo in ('categoria', 'estado', 'local'):
            self.fields[campo].widget.attrs['class'] = 'form-select'


def promedio(valores):
    return sum(valores, Decimal(0)) / len(valores) if valores else None


def stock_estado(disponible, referencia=0, minimo=0):
    if disponible <= 0:
        return 'agotado'
    if disponible < referencia * Decimal('0.20') or (minimo and disponible < minimo):
        return 'bajo'
    return 'ok'


def contexto_fichas(empresa, datos):
    versiones = list(ultimas_versiones(empresa).select_related('producto_empresa__producto__categoria')
                     .order_by('producto_empresa__producto__nombre', 'pk'))
    fichas = list(FichaInsumo.objects.filter(producto_empresa__empresa=empresa)
                  .select_related('producto_empresa__producto').order_by('producto_empresa__producto__nombre'))
    ids = {dato['producto_empresa_id'] for version in versiones for dato in version.ingredientes}
    inventario = ProductoEmpresa.objects.filter(empresa=empresa, pk__in=ids).in_bulk()
    unidades = dict(UnidadMedida.choices)
    categorias = {}
    filas, alertas = [], set()
    referencia_insumos = defaultdict(Decimal)
    for version in versiones:
        pe = version.producto_empresa
        categoria = pe.producto.categoria
        categorias[str(categoria.pk)] = categoria.nombre
        margen = ((pe.precio_venta - version.costo_porcion) / pe.precio_venta * 100
                  if pe.precio_venta else None)
        lineas, necesidades = [], defaultdict(Decimal)
        for dato in version.ingredientes:
            requerido = Decimal(dato.get('cantidad_bruta', dato['cantidad_inventario']))
            costo = Decimal(dato['costo_unitario'])
            clave = dato['producto_empresa_id']
            necesidades[clave] += requerido
            lineas.append({
                'id': clave, 'nombre': dato['nombre'], 'cantidad': Decimal(dato['cantidad']),
                'unidad': unidades.get(dato['unidad'], dato['unidad']),
                'unidad_costo': unidades.get(dato['unidad_inventario'], dato['unidad_inventario']),
                'costo': costo, 'subtotal': requerido * costo,
            })
        tandas, estados = [], {}
        for clave, requerido in necesidades.items():
            invent = inventario.get(clave)
            disponible = invent.stock if invent and invent.activo else Decimal(0)
            estados[clave] = stock_estado(disponible, requerido, invent.stock_minimo if invent else 0)
            referencia_insumos[clave] = max(requerido, referencia_insumos[clave])
            if estados[clave] != 'ok':
                alertas.add(clave)
            if requerido:
                tandas.append(max(Decimal(0), disponible / requerido))
        for linea in lineas:
            linea['estado'] = estados[linea['id']]
        porciones_stock = (min(tandas) * version.porciones).to_integral_value(rounding=ROUND_FLOOR) if tandas else 0
        nivel = 'agotado' if not porciones_stock else ('bajo' if 'bajo' in estados.values() else 'ok')
        filas.append({'version': version, 'pe': pe, 'categoria': categoria,
                      'margen': margen, 'stock': porciones_stock, 'estado': nivel, 'lineas': lineas})

    filtros = FiltrosRecetas(datos or None, empresa, categorias)
    filtros.is_valid()
    seleccion = filtros.cleaned_data if filtros.is_bound else {}
    categoria, estado = seleccion.get('categoria'), seleccion.get('estado')
    consulta = normalizar(seleccion.get('q', ''))
    pestana = next((tab for tab in PESTANAS if tab[0] == datos.get('tab')), PESTANAS[0])
    visibles = [
        fila for fila in filas
        if (not categoria or str(fila['categoria'].pk) == categoria)
        and (not estado or fila['estado'] == estado)
        and (not pestana[2] or any(p in normalizar(fila['categoria'].nombre) for p in pestana[2]))
        and (not consulta or consulta in normalizar(' '.join([
            fila['pe'].producto.nombre, fila['categoria'].nombre, *(l['nombre'] for l in fila['lineas']),
        ])))
    ]
    grupos = defaultdict(list)
    for ficha in fichas:
        pe = ficha.producto_empresa
        if consulta and consulta not in normalizar(f'{pe.producto.nombre} {ficha.get_clasificacion_display()}'):
            continue
        grupos[ficha.get_clasificacion_display()].append({
            'pe': pe, 'estado': stock_estado(pe.stock if pe.activo else 0, referencia_insumos[pe.pk], pe.stock_minimo),
            'costo': pe.costo_promedio or pe.precio_compra,
        })

    base_url = reverse('gastronomia:recetas')
    parametros = datos.copy()
    for nombre in ('receta', 'exportar', 'tab'):
        parametros.pop(nombre, None)
    enlaces = []
    for codigo, etiqueta, _ in PESTANAS:
        parametros['tab'] = codigo
        enlaces.append((etiqueta, f'{base_url}?{parametros.urlencode()}', codigo == pestana[0]))
    parametros['tab'] = pestana[0]
    for fila in visibles:
        parametros['receta'] = fila['version'].pk
        fila['url'] = f'{base_url}?{parametros.urlencode()}#insumos-receta'
    parametros.pop('receta', None)
    parametros['exportar'] = 'csv'
    receta = next((fila for fila in visibles if str(fila['version'].pk) == datos.get('receta')),
                  visibles[0] if visibles else None)
    return {
        'filtros': filtros, 'tab_actual': pestana[0], 'pestanas': enlaces, 'filas': visibles,
        'receta': receta, 'grupos': sorted(grupos.items()), 'exportar': f'{base_url}?{parametros.urlencode()}',
        'vigentes': len(filas), 'costo_promedio': promedio([fila['version'].costo_porcion for fila in filas]),
        'margen_promedio': promedio([fila['margen'] for fila in filas if fila['margen'] is not None]),
        'alertas': len(alertas), 'seccion_activa': 'gastronomia',
    }

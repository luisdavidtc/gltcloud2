from uuid import uuid4

from django import forms
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from core.modulos import requiere_modulo
from inventory.models import Category, Product
from security.privilegios import tiene_permiso
from tenants.models import Empresa

from .models import EstacionPreparacion, PlatoMenu
from .views import empresa_autorizada


class DatosRestauranteForm(forms.ModelForm):
    class Meta:
        model = Empresa
        fields = ('nombre_comercial', 'direccion', 'ciudad', 'telefono')


class PlatoForm(forms.Form):
    nombre = forms.CharField(label='Nombre del plato o bebida', max_length=150)
    categoria = forms.CharField(label='Categoría', max_length=100)
    precio = forms.DecimalField(label='Precio', min_value=0, max_digits=12, decimal_places=2)
    estacion = forms.ChoiceField(choices=EstacionPreparacion.choices, initial=EstacionPreparacion.COCINA, required=False)
    descripcion = forms.CharField(label='Descripción para la carta', max_length=1000, required=False,
                                  widget=forms.Textarea(attrs={'rows': 3, 'placeholder': 'Describe el plato de forma breve y atractiva.'}))
    imagen = forms.ImageField(label='Foto del plato o bebida', required=False)
    opciones = forms.CharField(
        label='Adicionales u opciones', max_length=500, required=False,
        widget=forms.TextInput(attrs={'placeholder': 'Ej.: aguacate, queso extra, sin cebolla'}),
        help_text='Escribe las opciones que el cliente puede solicitar, separadas por comas.',
    )
    visible = forms.BooleanField(label='Mostrar en el menú del mesero', initial=True, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            if isinstance(campo.widget, forms.CheckboxInput):
                campo.widget.attrs['class'] = 'form-check-input'
            elif isinstance(campo.widget, forms.Select):
                campo.widget.attrs['class'] = 'form-select'
            else:
                campo.widget.attrs['class'] = 'form-control'

    def clean_imagen(self):
        imagen = self.cleaned_data.get('imagen')
        if imagen and imagen.size > 5 * 1024 * 1024:
            raise forms.ValidationError('La imagen no puede superar 5 MB.')
        return imagen


class LineaPedidoForm(forms.Form):
    cantidad = forms.IntegerField(min_value=1, max_value=99)
    indicaciones = forms.CharField(max_length=250, required=False)


def platos_de(empresa):
    return PlatoMenu.objects.filter(
        producto_empresa__empresa=empresa,
    ).select_related('producto_empresa__producto__categoria').order_by(
        'producto_empresa__producto__categoria__nombre', 'producto_empresa__producto__nombre', 'pk',
    )


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def inicio(request):
    empresa = empresa_autorizada(request, 'gastronomia.panel')
    if empresa.configuracion_inicial_completa or not tiene_permiso(request, 'gastronomia.configurar'):
        return redirect('gastronomia:pedido')
    form = DatosRestauranteForm(
        request.POST if request.method == 'POST' else None, instance=empresa,
        initial={'nombre_comercial': ''},
    )
    if request.method == 'POST' and form.is_valid():
        restaurante = form.save(commit=False)
        restaurante.configuracion_inicial_completa = True
        restaurante.save(update_fields=[*form.fields, 'configuracion_inicial_completa'])
        return redirect('gastronomia:menu')
    return render(request, 'gastronomia/inicio.html', {'form': form})


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def menu(request, pk=None):
    empresa = empresa_autorizada(request, 'gastronomia.configurar')
    platos = platos_de(empresa)
    plato = get_object_or_404(platos, pk=pk) if pk else None
    inicial = {}
    if plato:
        disponible = plato.producto_empresa
        inicial = {
            'nombre': disponible.producto.nombre, 'categoria': disponible.producto.categoria.nombre,
            'precio': disponible.precio_venta, 'visible': plato.visible, 'estacion': plato.estacion,
            'descripcion': plato.descripcion, 'opciones': plato.opciones,
        }
    form = PlatoForm(request.POST if request.method == 'POST' else None,
                     request.FILES if request.method == 'POST' else None, initial=inicial)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            datos = form.cleaned_data
            categoria, _ = Category.obtener_o_crear(empresa, datos['categoria'])
            if plato is None:
                producto = Product.objects.create(
                    empresa=empresa, categoria=categoria, nombre=datos['nombre'],
                    codigo=f'menu-{uuid4().hex}', inventariable=False,
                )
                producto.compartir_con([empresa])
                disponible = producto.para_empresa(empresa)
                plato = PlatoMenu(producto_empresa=disponible)
            else:
                producto = disponible.producto
                producto.nombre = datos['nombre']
                producto.categoria = categoria
                producto.save(update_fields=['nombre', 'categoria', 'fecha_modificacion'])
                categoria.asegurar_disponible_en(empresa)
            disponible.precio_venta = datos['precio']
            disponible.save(update_fields=['precio_venta'])
            plato.visible = datos['visible']
            plato.estacion = datos['estacion'] or plato.estacion
            plato.descripcion = datos['descripcion']
            plato.opciones = datos['opciones']
            if datos.get('imagen'):
                plato.imagen = datos['imagen']
            plato.save()
        return redirect('gastronomia:menu')
    busqueda = request.GET.get('q', '').strip()[:100] if not plato else ''
    if busqueda:
        platos = platos.filter(producto_empresa__producto__nombre__icontains=busqueda)
    return render(request, 'gastronomia/menu.html', {
        'form': form, 'platos': platos, 'editando': plato, 'busqueda': busqueda,
        'seccion_activa': 'gastronomia',
    })


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def pedido(request):
    from .panel import navegacion

    empresa = empresa_autorizada(request, 'gastronomia.panel')
    platos = platos_de(empresa).filter(visible=True, producto_empresa__activo=True).select_related(
        'producto_empresa__producto', 'producto_empresa__producto__categoria',
    )
    clave = f'pedido_gastronomia_{request.user.pk}_{empresa.pk}'
    lineas = request.session.get(clave, {})
    errores = None
    if request.method == 'POST':
        accion = request.POST.get('accion')
        identificador = request.POST.get('linea', '')
        if accion == 'agregar':
            plato_id = request.POST.get('plato', '')
            plato = get_object_or_404(platos, pk=int(plato_id) if plato_id.isascii() and plato_id.isdecimal()
                                      and len(plato_id) <= 18 else None)
            existente = next((linea for linea in lineas.values()
                              if linea['plato'] == plato.pk and not linea.get('indicaciones')), None)
            if existente and existente['cantidad'] < 99:
                existente['cantidad'] += 1
            elif len(lineas) < 50:
                lineas[uuid4().hex] = {'plato': plato.pk, 'cantidad': 1, 'indicaciones': ''}
            else:
                errores = ['Alcanzaste el máximo de 50 líneas en este borrador.']
        elif accion == 'restar':
            linea = lineas.get(identificador)
            if linea and linea['cantidad'] > 1:
                linea['cantidad'] -= 1
            else:
                lineas.pop(identificador, None)
        elif accion == 'quitar':
            lineas.pop(identificador, None)
        elif accion == 'eliminar':
            lineas.pop(identificador, None)
        elif accion == 'guardar' and identificador in lineas:
            form = LineaPedidoForm(request.POST)
            if form.is_valid():
                lineas[identificador].update(form.cleaned_data)
            else:
                errores = form.errors
        if not errores:
            request.session[clave] = lineas
            return redirect('gastronomia:pedido')

    por_id = {plato.pk: plato for plato in platos}
    detalle = []
    cantidades = {}
    for identificador, linea in lineas.items():
        plato = por_id.get(linea['plato'])
        if plato is not None:
            cantidades[plato.pk] = cantidades.get(plato.pk, 0) + linea['cantidad']
            detalle.append({
                **linea, 'id': identificador, 'producto': plato.producto_empresa,
                'subtotal': plato.producto_empresa.precio_venta * linea['cantidad'],
            })
    for plato in por_id.values():
        plato.cantidad_borrador = cantidades.get(plato.pk, 0)
    categorias = sorted({
        (plato.producto_empresa.producto.categoria_id, plato.producto_empresa.producto.categoria.nombre)
        for plato in por_id.values() if plato.producto_empresa.producto.categoria_id
    }, key=lambda fila: fila[1].casefold())
    nav = navegacion(request, empresa)
    return render(request, 'gastronomia/pedido.html', {
        'platos': por_id.values(), 'detalle': detalle, 'errores': errores,
        'categorias': categorias, 'cantidades': cantidades, 'nav': nav,
        'total': sum(linea['subtotal'] for linea in detalle),
        'total_unidades': sum(linea['cantidad'] for linea in detalle),
        'seccion_activa': 'gastronomia',
    })

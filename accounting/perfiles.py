from django import forms
from django.core.exceptions import PermissionDenied

from core.modulos import empresa_tiene_modulo
from inventory.models import TipoIVA
from security.privilegios import tiene_permiso
from security.services import obtener_modulo_protegido, requiere_verificacion

from .models import ConfiguracionContable, CuentaContable, ImpuestoContable, PerfilContableInventario


CUENTAS = {
    'ingresos': 'cuenta_ingresos_ventas', 'inventario': 'cuenta_inventario_compras',
    'costo_venta': 'cuenta_costo_ventas', 'devoluciones': 'cuenta_ingresos_ventas',
}
RETENCIONES = {
    'retefuente': 'Retención en la fuente', 'reteiva': 'ReteIVA', 'reteica': 'ReteICA',
}


class PerfilInventarioForm(forms.ModelForm):
    class Meta:
        model = PerfilContableInventario
        fields = ('cuenta_interna', *CUENTAS, 'tipo_iva', 'tarifa_iva',
                  *[campo for tipo in RETENCIONES for campo in (tipo, f'excluir_{tipo}')])
        labels = {
            'cuenta_interna': 'Cuenta interna',
            'ingresos': 'Cuenta PUC de ingresos',
            'inventario': 'Cuenta PUC de inventario',
            'costo_venta': 'Cuenta PUC de costo de venta',
            'devoluciones': 'Cuenta PUC de devoluciones',
            'tipo_iva': 'Tratamiento de IVA de venta',
            'tarifa_iva': 'Tarifa de IVA de venta (%)',
            **RETENCIONES,
            **{f'excluir_{tipo}': f'Excluir {nombre} del perfil efectivo' for tipo, nombre in RETENCIONES.items()},
        }

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        cuentas = CuentaContable.objects.filter(empresa=empresa, activa=True, acepta_movimiento=True)
        for campo in CUENTAS:
            self.fields[campo].queryset = cuentas.order_by('codigo')
            self.fields[campo].empty_label = 'Heredar'
        for tipo in RETENCIONES:
            impuestos = ImpuestoContable.objects.filter(empresa=empresa, activo=True, tipo=tipo)
            self.fields[tipo].queryset = impuestos
            self.fields[tipo].empty_label = 'Heredar'
        self.fields['tipo_iva'].choices = [('', 'Heredar'), *TipoIVA.choices]
        for campo in self.fields.values():
            if isinstance(campo.widget, forms.CheckboxInput):
                campo.widget.attrs['class'] = 'form-check-input'
            elif isinstance(campo.widget, forms.Select):
                campo.widget.attrs['class'] = 'form-select'
            else:
                campo.widget.attrs['class'] = 'form-control'

    def clean(self):
        datos = super().clean()
        tratamiento, tarifa = datos.get('tipo_iva'), datos.get('tarifa_iva')
        if tratamiento == TipoIVA.GRAVADO and (tarifa is None or tarifa <= 0):
            self.add_error('tarifa_iva', 'Indica una tarifa mayor que cero para IVA gravado.')
        elif tratamiento != TipoIVA.GRAVADO and tarifa not in (None, 0):
            self.add_error('tarifa_iva', 'La tarifa positiva solo corresponde al IVA gravado.')
        elif not tratamiento and tarifa is not None:
            self.add_error('tarifa_iva', 'Deja la tarifa vacía para heredar el tratamiento.')
        for tipo in RETENCIONES:
            if datos.get(tipo) and datos.get(f'excluir_{tipo}'):
                self.add_error(tipo, 'Selecciona una regla o marca la exclusión.')
        return datos


def perfil_para_inventario(request, empresa, producto=None):
    """Separa la edición contable de los permisos ordinarios de inventario."""
    if not empresa_tiene_modulo(empresa, 'contabilidad'):
        return None
    enviado = request.method == 'POST' and request.POST.get('editar_perfil_contable') == '1'
    acceso = (
        (request.user.is_superuser or request.user.rol_en(empresa) in ('admin', 'contador'))
        and tiene_permiso(request, 'contabilidad.ver')
        and not requiere_verificacion(request, obtener_modulo_protegido('contabilidad'))
    )
    if not acceso:
        if enviado:
            raise PermissionDenied('Abre Contabilidad con un usuario autorizado antes de editar el perfil.')
        return None
    perfil = (PerfilContableInventario.objects.filter(empresa=empresa, producto=producto).first()
              if producto is not None else None)
    return PerfilInventarioForm(
        request.POST if enviado else None,
        empresa=empresa, instance=perfil or PerfilContableInventario(empresa=empresa),
        prefix='perfil_contable',
    )


def guardar_perfil_producto(formulario, producto):
    if formulario is None or not formulario.is_bound or not formulario.has_changed():
        return
    perfil = formulario.save(commit=False)
    perfil.producto = producto
    perfil.save()


def resolver_perfil(empresa, producto):
    """Devuelve (valor, origen) por campo. Esta consulta no modifica documentos."""
    categoria_id = producto.categoria_id
    perfiles = PerfilContableInventario.objects.filter(empresa=empresa)
    categorias = perfiles.filter(categoria_id=categoria_id).first() if categoria_id else None
    individual = perfiles.filter(producto=producto).first() if producto.pk else None
    configuracion = ConfiguracionContable.objects.filter(empresa=empresa).first()
    resultado = {}
    for campo, defecto in {'cuenta_interna': None, **CUENTAS}.items():
        resultado[campo] = next(
            ((valor, nombre) for perfil, nombre in ((individual, 'Producto'), (categorias, 'Categoría'))
             if (valor := getattr(perfil, campo, None))),
            (getattr(configuracion, defecto, None) if defecto else None, 'Empresa' if defecto else ''),
        )
    perfil_iva, fuente_iva = next(
        ((perfil, nombre) for perfil, nombre in ((individual, 'Producto'), (categorias, 'Categoría'))
         if getattr(perfil, 'tipo_iva', '')),
        (None, 'IVA actual del producto'),
    )
    resultado['tipo_iva'] = (TipoIVA(perfil_iva.tipo_iva).label if perfil_iva else producto.get_tipo_iva_venta_display(), fuente_iva)
    resultado['tarifa_iva'] = ((perfil_iva.tarifa_iva or 0) if perfil_iva else producto.impuesto_venta_porcentaje, fuente_iva)
    for tipo in RETENCIONES:
        resultado[tipo] = (None, '')
        for perfil, fuente in ((individual, 'Producto'), (categorias, 'Categoría')):
            if getattr(perfil, f'excluir_{tipo}', False):
                resultado[tipo] = ('Excluida', fuente)
                break
            regla = getattr(perfil, tipo, None)
            if regla:
                resultado[tipo] = (regla, fuente)
                break
    return resultado

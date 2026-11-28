"""Formularios de Servicio Técnico."""

from django import forms

from clients.models import Client
from inventory.forms import PrecioField
from inventory.models import Category, TipoIVA

from .models import Equipo, GarantiaServicio, RepairEvidence, RepairOrder, TecnicoServicio


class RepairOrderForm(forms.ModelForm):
    """Formulario de creación/edición de la cabecera de la orden de servicio."""

    TIPOS_EQUIPO = (
        'CELULAR', 'TABLET', 'COMPUTADOR', 'IMPRESORA', 'CONSOLA',
        'ELECTRODOMESTICO', 'PARLANTE', 'LAPTOP', 'MONITOR', 'TV', 'OTRO',
    )
    equipo = forms.ChoiceField(
        label='Tipo de equipo', choices=[('', 'Selecciona un tipo')] + [(tipo, tipo) for tipo in TIPOS_EQUIPO],
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    OPCIONES_IVA = (
        (TipoIVA.GRAVADO, 'IVA incluido'),
        (TipoIVA.EXCLUIDO, 'Excluido de IVA'),
        (TipoIVA.EXENTO, 'Exento de IVA'),
    )
    tipo_iva_mano_obra = forms.ChoiceField(choices=OPCIONES_IVA, required=False, initial=TipoIVA.GRAVADO,
                                          widget=forms.Select(attrs={'class': 'form-select'}))
    costo_estimado = PrecioField(required=False, max_digits=14, label='Costo estimado')

    class Meta:
        model = RepairOrder
        fields = (
            'cliente', 'tecnico_servicio', 'equipo', 'marca', 'modelo_equipo', 'color',
            'imei', 'imei2', 'numero_serie', 'patron_acceso', 'accesorios_entregados',
            'estado_fisico', 'chk_pantalla', 'chk_camara', 'chk_tapa', 'chk_botones',
            'chk_microfono', 'chk_parlante',
            'falla_reportada', 'diagnostico', 'concepto_servicio', 'mano_obra',
            'tipo_iva_mano_obra', 'observaciones', 'fecha_entrega_prevista', 'hora_entrega_prevista', 'costo_estimado',
        )
        widgets = {
            'cliente': forms.Select(attrs={'class': 'form-select'}),
            'tecnico_servicio': forms.Select(attrs={'class': 'form-select'}),
            'hora_entrega_prevista': forms.TimeInput(format='%H:%M', attrs={'class': 'form-control', 'type': 'time'}),
            'fecha_entrega_prevista': forms.DateInput(format='%Y-%m-%d', attrs={'class': 'form-control', 'type': 'date'}),
            'marca': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: Samsung, Apple...'}),
            'modelo_equipo': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: Galaxy S21'}),
            'color': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: Negro'}),
            'imei': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'IMEI 1'}),
            'imei2': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'IMEI 2 (opcional)'}),
            'numero_serie': forms.TextInput(attrs={'class': 'form-control'}),
            'patron_acceso': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: 1234 o patrón en L'}),
            'accesorios_entregados': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: Cargador original, funda...'}),
            'estado_fisico': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: Pantalla quebrada'}),
            'chk_pantalla': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'chk_camara': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'chk_tapa': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'chk_botones': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'chk_microfono': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'chk_parlante': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'falla_reportada': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'diagnostico': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'concepto_servicio': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Ej: Cambio de pantalla OLED iPhone 13',
            }),
            'mano_obra': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
            'observaciones': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa or getattr(self.instance, 'empresa', None)

        self.fields['tecnico_servicio'].queryset = TecnicoServicio.objects.filter(
            empresa=self.empresa, activo=True,
        )
        self.fields['diagnostico'].required = False

        if self.empresa:
            # Misma regla que el POS / client_modal_list: clientes disponibles
            # en esta empresa (propios o compartidos vía ClienteEmpresa).
            from clients.models import ClienteEmpresa
            self.fields['cliente'].queryset = Client.objects.filter(
                pk__in=ClienteEmpresa.objects.filter(
                    empresa=self.empresa, activo=True,
                ).values('cliente_id'),
            ).order_by('nombre', 'apellido')

    def clean(self):
        datos = super().clean()
        if datos.get('tipo_iva_mano_obra') == '':
            datos['tipo_iva_mano_obra'] = TipoIVA.GRAVADO
        for campo in ('marca', 'modelo_equipo', 'color', 'imei', 'imei2', 'numero_serie', 'patron_acceso',
                      'accesorios_entregados', 'estado_fisico', 'falla_reportada', 'diagnostico'):
            if campo in datos:
                datos[campo] = datos[campo].upper()
        fecha = datos.get('fecha_entrega_prevista')
        hora = datos.get('hora_entrega_prevista')
        if fecha and not hora and 'hora_entrega_prevista' not in self.errors:
            self.add_error('hora_entrega_prevista', 'Indica la hora de entrega.')
        if hora and not fecha and 'fecha_entrega_prevista' not in self.errors:
            self.add_error('fecha_entrega_prevista', 'Indica la fecha de entrega.')
        return datos


class TecnicoServicioForm(forms.ModelForm):
    class Meta:
        model = TecnicoServicio
        fields = ('nombre', 'porcentaje', 'categoria', 'activo')
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'porcentaje': forms.NumberInput(attrs={'class': 'form-control'}),
            'categoria': forms.Select(attrs={'class': 'form-select'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa
        self.fields['categoria'].queryset = Category.objects.filter(empresa=empresa)

    def clean_nombre(self):
        nombre = self.cleaned_data['nombre']
        otros_nombres = TecnicoServicio.objects.filter(empresa=self.empresa).exclude(
            pk=self.instance.pk,
        ).values_list('nombre', flat=True)
        if any(otro.upper() == nombre.upper() for otro in otros_nombres.iterator()):
            raise forms.ValidationError('Ya existe un técnico con este nombre.')
        return nombre.upper()


class RepairStatusForm(forms.Form):
    """Formulario para actualizar el estado de la orden (workflow)."""

    nuevo_estado = forms.ChoiceField(
        label='Nuevo estado',
        widget=forms.Select(attrs={'class': 'form-select erp-search-select', 'data-placeholder': 'Buscar duración...'}),
    )
    nota = forms.CharField(
        label='Nota (opcional)',
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
    )

    def __init__(self, *args, orden=None, **kwargs):
        super().__init__(*args, **kwargs)
        if orden is not None:
            # Solo mostrar estados válidos para la transición + el actual
            opciones = [(orden.estado, orden.get_estado_display() + ' (actual)')]
            for estado in orden.transiciones_validas():
                opciones.append((estado, dict(RepairOrder.Estado.choices)[estado]))
            self.fields['nuevo_estado'].choices = opciones


class RepairEvidenceForm(forms.ModelForm):
    """Formulario para subir una foto de evidencia a una orden de servicio."""

    class Meta:
        model = RepairEvidence
        fields = ('imagen', 'visibilidad', 'descripcion')
        widgets = {
            'imagen': forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'visibilidad': forms.Select(attrs={'class': 'form-select'}),
            'descripcion': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Opcional, ej: Pantalla antes de reparar',
            }),
        }


class EquipoForm(forms.ModelForm):
    class Meta:
        model = Equipo
        fields = (
            'cliente', 'tipo', 'marca', 'modelo', 'color', 'numero_serie',
            'imei', 'imei2', 'caracteristicas', 'foto', 'estado', 'notas',
        )
        widgets = {
            'cliente': forms.Select(attrs={'class': 'form-select erp-search-select', 'data-placeholder': 'Buscar cliente...'}),
            'tipo': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Celular, Tablet, Laptop...'}),
            'marca': forms.TextInput(attrs={'class': 'form-control'}),
            'modelo': forms.TextInput(attrs={'class': 'form-control'}),
            'color': forms.TextInput(attrs={'class': 'form-control'}),
            'numero_serie': forms.TextInput(attrs={'class': 'form-control'}),
            'imei': forms.TextInput(attrs={'class': 'form-control'}),
            'imei2': forms.TextInput(attrs={'class': 'form-control'}),
            'caracteristicas': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'foto': forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'estado': forms.Select(attrs={'class': 'form-select'}),
            'notas': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa or getattr(self.instance, 'empresa', None)
        if self.empresa:
            try:
                from clients.tenant_utils import clientes_de_empresa
                self.fields['cliente'].queryset = clientes_de_empresa(self.empresa)
            except Exception:
                self.fields['cliente'].queryset = Client.objects.filter(empresa=self.empresa)

    def clean_numero_serie(self):
        serie = (self.cleaned_data.get('numero_serie') or '').strip()
        if not serie or not self.empresa:
            return serie
        qs = Equipo.objects.filter(empresa=self.empresa, numero_serie=serie)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError('Ya existe un equipo con este número de serie en la empresa.')
        return serie

    def clean_imei(self):
        imei = (self.cleaned_data.get('imei') or '').strip()
        if not imei or not self.empresa:
            return imei
        qs = Equipo.objects.filter(empresa=self.empresa, imei=imei)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError('Ya existe un equipo con este IMEI en la empresa.')
        return imei


# Bind model after class definition (avoids circular import at Meta body time)
class GarantiaServicioForm(forms.ModelForm):
    meses = forms.ChoiceField(
        label='Duración (meses)',
        choices=[(1, '1 mes'), (3, '3 meses'), (6, '6 meses'), (12, '12 meses'),
                 (18, '18 meses'), (24, '24 meses'), (36, '36 meses')],
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    class Meta:
        model = GarantiaServicio
        fields = (
            'cliente', 'equipo', 'orden', 'origen', 'fecha_inicio',
            'fecha_vencimiento', 'cobertura', 'condiciones',
        )
        widgets = {
            'cliente': forms.Select(attrs={'class': 'form-select erp-search-select', 'data-placeholder': 'Buscar cliente...'}),
            'equipo': forms.Select(attrs={'class': 'form-select erp-search-select', 'data-placeholder': 'Buscar equipo...'}),
            'orden': forms.Select(attrs={'class': 'form-select erp-search-select', 'data-placeholder': 'Buscar orden...'}),
            'origen': forms.Select(attrs={'class': 'form-select erp-search-select', 'data-placeholder': 'Buscar origen...'}),
            'fecha_inicio': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'fecha_vencimiento': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'cobertura': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: Mano de obra y repuesto pantalla'}),
            'condiciones': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa or getattr(self.instance, 'empresa', None)
        if self.empresa:
            try:
                from clients.tenant_utils import clientes_de_empresa
                self.fields['cliente'].queryset = clientes_de_empresa(self.empresa)
            except Exception:
                self.fields['cliente'].queryset = Client.objects.filter(empresa=self.empresa)
            self.fields['equipo'].queryset = Equipo.objects.filter(empresa=self.empresa).select_related('cliente')
            self.fields['equipo'].required = False
            self.fields['orden'].queryset = RepairOrder.objects.filter(
                empresa=self.empresa,
            ).order_by('-fecha_recepcion')[:200]
            self.fields['orden'].required = False
        self.fields['fecha_vencimiento'].required = False



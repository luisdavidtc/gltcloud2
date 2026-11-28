"""
Formularios de la app repairs.

Auditoría de arquitectura multiempresa: `RepairOrderForm` ahora recibe
la empresa actual (`empresa=...`, la pasa la vista) y filtra el
selector de `cliente` para que solo se puedan elegir clientes de esa
empresa — antes usaba el queryset por defecto de Django, que mostraba
clientes de todas las empresas. El selector de `tecnico` sigue sin
filtrar por empresa: `accounts.CustomUser` todavía no tiene su propio
campo `empresa` (eso está planeado para la Fase D del plan multiempresa,
junto con el middleware), así que por ahora se limita solo por rol,
igual que antes. Se documenta como una limitación conocida, no un
descuido.
"""

from django import forms

from clients.models import Client

from .models import Equipo, GarantiaServicio, RepairEvidence, RepairOrder


class RepairOrderForm(forms.ModelForm):
    """Formulario de creación/edición de la cabecera de la orden de servicio."""

    class Meta:
        model = RepairOrder
        fields = (
            'cliente', 'tecnico', 'equipo', 'marca', 'modelo_equipo', 'color',
            'imei', 'imei2', 'numero_serie', 'patron_acceso', 'accesorios_entregados',
            'estado_fisico', 'chk_pantalla', 'chk_camara', 'chk_tapa', 'chk_botones',
            'chk_microfono', 'chk_parlante',
            'falla_reportada', 'diagnostico', 'concepto_servicio', 'mano_obra',
            'iva_porcentaje', 'observaciones',
        )
        widgets = {
            'cliente': forms.Select(attrs={'class': 'form-select'}),
            'tecnico': forms.Select(attrs={'class': 'form-select'}),
            'equipo': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: Celular, Tablet...'}),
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
            'iva_porcentaje': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'max': '100'}),
            'observaciones': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa or getattr(self.instance, 'empresa', None)

        # Limitar el selector de técnico a usuarios con rol técnico o admin
        from accounts.models import CustomUser
        self.fields['tecnico'].queryset = CustomUser.objects.filter(
            role__in=[CustomUser.Roles.TECNICO, CustomUser.Roles.ADMIN]
        )
        self.fields['tecnico'].required = False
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



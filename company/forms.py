"""
Formularios de la app company.

Un ModelForm por sección de configuración, para poder mostrarlos como
pestañas independientes y guardarlos por separado sin afectar las demás
secciones.
"""

from django import forms

from .models import (
    BrandingSettings,
    Company,
    EmailSettings,
    InvoiceSettings,
    PaymentMethod,
    PrintSettings,
    SalesSettings,
    WhatsAppSettings,
)

_TEXT = forms.TextInput(attrs={'class': 'form-control'})
_TEXTAREA = forms.Textarea(attrs={'class': 'form-control', 'rows': 3})
_SELECT = forms.Select(attrs={'class': 'form-select'})
_CHECK = forms.CheckboxInput(attrs={'class': 'form-check-input'})
_NUMBER = forms.NumberInput(attrs={'class': 'form-control'})
_DATE = forms.DateInput(attrs={'class': 'form-control', 'type': 'date'})
_COLOR = forms.TextInput(attrs={'class': 'form-control form-control-color', 'type': 'color'})
_FILE = forms.ClearableFileInput(attrs={'class': 'form-control'})


from core.modulos import empresa_tiene_modulo

from .eventos_notificacion import EVENTOS_NOTIFICABLES, EVENTOS_SERVICIO


class CompanyForm(forms.ModelForm):
    """Sección: Empresa (datos generales, fiscales y regionales)."""

    notificar_correo = forms.BooleanField(
        label='Activar notificaciones por correo electrónico', required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}),
    )
    eventos_correo = forms.MultipleChoiceField(
        label='Eventos por correo electrónico', required=False, choices=EVENTOS_NOTIFICABLES,
        widget=forms.CheckboxSelectMultiple,
    )
    notificar_whatsapp = forms.BooleanField(
        label='Activar notificaciones por WhatsApp', required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}),
    )
    eventos_whatsapp = forms.MultipleChoiceField(
        label='Eventos por WhatsApp', required=False, choices=EVENTOS_NOTIFICABLES,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        empresa = self.instance.empresa if self.instance.empresa_id else None
        self.notifica_servicios = empresa_tiene_modulo(empresa, 'reparaciones')
        preferencias = self.instance.preferencias_notificaciones or {}
        for canal in ('correo', 'whatsapp'):
            if self.notifica_servicios:
                self.fields[f'eventos_{canal}'].choices = EVENTOS_NOTIFICABLES + EVENTOS_SERVICIO
            seleccion = preferencias.get(canal, {})
            self.initial.setdefault(f'notificar_{canal}', seleccion.get('activo', False))
            self.initial.setdefault(f'eventos_{canal}', seleccion.get('eventos', []))

    def save(self, commit=True):
        empresa = super().save(commit=False)
        if 'configurar_notificaciones' in self.data:
            preferencias = empresa.preferencias_notificaciones or {}
            for canal in ('correo', 'whatsapp'):
                eventos = self.cleaned_data[f'eventos_{canal}']
                if not self.notifica_servicios:
                    guardados = preferencias.get(canal, {}).get('eventos', [])
                    eventos += [codigo for codigo, _ in EVENTOS_SERVICIO if codigo in guardados]
                preferencias[canal] = {'activo': self.cleaned_data[f'notificar_{canal}'], 'eventos': eventos}
            empresa.preferencias_notificaciones = preferencias
        if commit:
            empresa.save()
            self.save_m2m()
        return empresa

    def clean(self):
        datos = super().clean()
        if not datos.get('cuentas_contables_activas'):
            datos['asientos_automaticos_activos'] = False
        return datos

    class Meta:
        model = Company
        fields = (
            'nombre_comercial', 'razon_social', 'representante_legal', 'nit', 'tipo_empresa',
            'regimen_tributario', 'responsable_iva', 'actividad_economica',
            'direccion', 'pais', 'departamento', 'municipio', 'codigo_postal',
            'telefono', 'whatsapp', 'correo', 'sitio_web',
            'cuentas_contables_activas', 'asientos_automaticos_activos',
            'moneda', 'simbolo_moneda', 'idioma', 'zona_horaria',
        )
        widgets = {
            'nombre_comercial': _TEXT,
            'razon_social': _TEXT,
            'representante_legal': _TEXT,
            'nit': _TEXT,
            'tipo_empresa': _SELECT,
            'regimen_tributario': _SELECT,
            'responsable_iva': _CHECK,
            'actividad_economica': _TEXT,
            'direccion': _TEXT,
            'pais': _TEXT,
            'departamento': _TEXT,
            'municipio': _TEXT,
            'codigo_postal': _TEXT,
            'telefono': _TEXT,
            'whatsapp': _TEXT,
            'correo': forms.EmailInput(attrs={'class': 'form-control'}),
            'sitio_web': forms.URLInput(attrs={'class': 'form-control'}),
            'cuentas_contables_activas': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'asientos_automaticos_activos': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'moneda': _SELECT,
            'simbolo_moneda': _TEXT,
            'idioma': _SELECT,
            'zona_horaria': _TEXT,
        }


class BrandingSettingsForm(forms.ModelForm):
    """Sección: Identidad Visual."""

    class Meta:
        model = BrandingSettings
        fields = (
            'logo_principal', 'logo_impresion', 'favicon',
            'color_primario', 'color_secundario', 'color_botones', 'tema',
            'menu_lateral',
        )
        widgets = {
            'logo_principal': _FILE,
            'logo_impresion': _FILE,
            'favicon': _FILE,
            'color_primario': _COLOR,
            'color_secundario': _COLOR,
            'color_botones': _COLOR,
            'tema': _SELECT,
            'menu_lateral': _SELECT,
        }


class InvoiceSettingsForm(forms.ModelForm):
    """Sección: Facturación (numeración y resolución DIAN)."""

    class Meta:
        model = InvoiceSettings
        fields = (
            'prefijo_facturacion', 'consecutivo_inicial', 'consecutivo_actual',
            'resolucion_dian', 'fecha_resolucion', 'fecha_vencimiento_resolucion',
            'tipo_documento', 'nota_legal', 'politica_devolucion', 'mensaje_agradecimiento',
            'condiciones_servicio_tecnico',
        )
        widgets = {
            'prefijo_facturacion': _TEXT,
            'consecutivo_inicial': _NUMBER,
            'consecutivo_actual': _NUMBER,
            'resolucion_dian': _TEXT,
            'fecha_resolucion': _DATE,
            'fecha_vencimiento_resolucion': _DATE,
            'tipo_documento': _SELECT,
            'nota_legal': _TEXTAREA,
            'politica_devolucion': _TEXTAREA,
            'mensaje_agradecimiento': _TEXT,
            'condiciones_servicio_tecnico': _TEXTAREA,
        }


class SalesSettingsForm(forms.ModelForm):
    """Sección: configuración del módulo de Ventas."""

    class Meta:
        model = SalesSettings
        fields = (
            'permitir_venta_sin_stock', 'aplicar_iva_defecto', 'iva_defecto_porcentaje',
            'redondear_precios', 'mostrar_imagen_producto', 'mostrar_codigo_barras',
            'mostrar_descuento', 'mostrar_desglose_servicio_tecnico',
        )
        widgets = {
            'permitir_venta_sin_stock': _CHECK,
            'aplicar_iva_defecto': _CHECK,
            'iva_defecto_porcentaje': _NUMBER,
            'redondear_precios': _CHECK,
            'mostrar_imagen_producto': _CHECK,
            'mostrar_codigo_barras': _CHECK,
            'mostrar_descuento': _CHECK,
            'mostrar_desglose_servicio_tecnico': _CHECK,
        }


class PrintSettingsForm(forms.ModelForm):
    """Sección: configuración de Impresión."""

    fuente_ticket = forms.IntegerField(
        label='Tamaño de letra del ticket (pt)', min_value=7, max_value=12,
        required=False, widget=_NUMBER,
    )

    def clean_fuente_ticket(self):
        return self.cleaned_data['fuente_ticket'] or self.instance.fuente_ticket

    def clean_margenes(self):
        texto = self.cleaned_data['margenes']
        valores = [v.strip() for v in texto.split(',')]
        if len(valores) != 4 or not all(v.isascii() and v.isdecimal() and len(v) <= 2 for v in valores):
            raise forms.ValidationError('Escribe cuatro márgenes enteros en milímetros, separados por comas.')
        if any(int(v) > 12 for v in valores):
            raise forms.ValidationError('Cada margen puede ser de 0 a 12 mm.')
        return ','.join(valores)

    class Meta:
        model = PrintSettings
        fields = (
            'tamano_ticket', 'margenes', 'mostrar_logo', 'mostrar_qr',
            'mostrar_codigo_barras', 'copias_defecto', 'fuente_ticket', 'auto_imprimir_pos',
            'ticket_observaciones', 'ticket_telefono_cliente', 'condiciones_garantia_venta',
        )
        widgets = {
            'auto_imprimir_pos': _CHECK,
            'ticket_observaciones': _CHECK,
            'ticket_telefono_cliente': _CHECK,
            'condiciones_garantia_venta': _TEXTAREA,
            'tamano_ticket': _SELECT,
            'margenes': _TEXT,
            'mostrar_logo': _CHECK,
            'mostrar_qr': _CHECK,
            'mostrar_codigo_barras': _CHECK,
            'copias_defecto': _NUMBER,
        }


class WhatsAppSettingsForm(forms.ModelForm):
    """Sección: configuración de WhatsApp."""

    class Meta:
        model = WhatsAppSettings
        fields = ('numero_principal', 'mensaje_venta', 'mensaje_reparacion', 'mensaje_garantia')
        widgets = {
            'numero_principal': _TEXT,
            'mensaje_venta': _TEXTAREA,
            'mensaje_reparacion': _TEXTAREA,
            'mensaje_garantia': _TEXTAREA,
        }


class EmailSettingsForm(forms.ModelForm):
    """Sección: configuración de Correo."""

    class Meta:
        model = EmailSettings
        fields = ('nombre_remitente', 'correo_remitente', 'firma', 'plantilla_html')
        widgets = {
            'nombre_remitente': _TEXT,
            'correo_remitente': forms.EmailInput(attrs={'class': 'form-control'}),
            'firma': _TEXTAREA,
            'plantilla_html': forms.Textarea(attrs={'class': 'form-control', 'rows': 6}),
        }


class PaymentMethodForm(forms.ModelForm):
    """Crear/editar un método de pago de la empresa (Configuración →
    Métodos de pago). `company` la asigna la vista (siempre la de la
    empresa actual, nunca este formulario); `orden` se gestiona con los
    botones de subir/bajar del listado."""

    campos_convenio = ('tercero_convenio', 'cuenta_convenio', 'exige_autorizacion',
                       'exige_voucher', 'exige_beneficiario', 'admite_mixto')

    def __init__(self, *args, company=None, **kwargs):
        from accounting.models import CuentaContable
        from clients.models import Client

        super().__init__(*args, **kwargs)
        company = company or (self.instance.company if self.instance.company_id else None)
        empresa = company.empresa if company else None
        self.fields['tercero_convenio'].queryset = Client.objects.filter(empresa=empresa) if empresa else Client.objects.none()
        self.fields['cuenta_convenio'].queryset = (
            CuentaContable.objects.filter(empresa=empresa, activa=True, acepta_movimiento=True, clase='1')
            if empresa else CuentaContable.objects.none()
        )

    def clean(self):
        datos = super().clean()
        tercero, cuenta = datos.get('tercero_convenio'), datos.get('cuenta_convenio')
        if bool(tercero) != bool(cuenta):
            raise forms.ValidationError('Indica el tercero y la cuenta puente para configurar un convenio.')
        from django.utils.text import slugify

        codigo = datos.get('codigo') or slugify(datos.get('nombre', ''))
        if tercero and (datos.get('afecta_caja') or codigo in {
            'efectivo', 'credito', 'plan_separe', 'plan-separe', 'saldo-favor', 'saldo_favor', 'caja-mayor', 'wompi',
        }):
            raise forms.ValidationError('Usa un método propio para el convenio y deja desactivado Afecta caja.')
        if self.instance.pk and bool(tercero) != self.instance.es_convenio:
            if self.instance.en_uso or self.instance.movimientos.exists():
                raise forms.ValidationError('Crea un método nuevo para cambiar la clase de un medio de pago ya usado.')
        return datos

    class Meta:
        model = PaymentMethod
        fields = ('nombre', 'codigo', 'icono', 'afecta_caja', 'activo', 'tercero_convenio',
                  'cuenta_convenio', 'exige_autorizacion', 'exige_voucher', 'exige_beneficiario', 'admite_mixto')
        widgets = {
            'nombre': _TEXT,
            'codigo': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Se genera solo si se deja en blanco'}),
            'icono': forms.TextInput(attrs={'class': 'form-control', 'maxlength': 10, 'placeholder': '💳'}),
            'afecta_caja': _CHECK,
            'activo': _CHECK,
            'tercero_convenio': forms.Select(attrs={'class': 'form-select'}),
            'cuenta_convenio': forms.Select(attrs={'class': 'form-select'}),
            'exige_autorizacion': _CHECK,
            'exige_voucher': _CHECK,
            'exige_beneficiario': _CHECK,
            'admite_mixto': _CHECK,
        }
        help_texts = {
            'afecta_caja': 'Márcalo solo si este método entrega dinero físico (ej. Efectivo): suma al saldo de caja.',
        }

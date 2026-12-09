from django import forms

from purchases.facturas_ocr import validar_archivo

MAX_GUIA = 3 * 1024 * 1024

GRUPOS = (
    ('Guía y paquete', (
        ('numero', 'Número de guía'), ('transportadora', 'Transportadora'),
        ('fecha_emision', 'Fecha de emisión'), ('fecha_estimada', 'Fecha estimada'),
        ('largo', 'Largo'), ('ancho', 'Ancho'), ('alto', 'Alto'), ('unidad', 'Unidad de dimensiones'),
        ('tipo_paquete', 'Tipo de paquete'), ('cantidad_paquetes', 'Cantidad de paquetes'),
        ('volumen', 'Volumen'), ('peso', 'Peso'), ('unidad_peso', 'Unidad de peso'), ('valor_declarado', 'Valor declarado'),
    )),
    ('Remitente', (
        ('envia_nombre', 'Nombre o empresa'), ('envia_telefono', 'Teléfono del remitente'),
        ('envia_cp', 'Código postal de origen'), ('envia_barrio', 'Barrio de origen'),
        ('envia_documento', 'NIT o documento de origen'),
        ('envia_direccion', 'Dirección del remitente'), ('envia_ciudad', 'Ciudad del remitente'),
    )),
    ('Destinatario', (
        ('recibe_nombre', 'Nombre del destinatario'), ('recibe_documento', 'Documento'),
        ('recibe_telefono', 'Teléfono del destinatario'), ('recibe_direccion', 'Dirección del destinatario'),
        ('recibe_ciudad', 'Ciudad del destinatario'), ('recibe_departamento', 'Departamento'),
        ('recibe_cp', 'Código postal de destino'), ('recibe_barrio', 'Barrio de destino'),
        ('observaciones', 'Observaciones de envío'), ('referencias', 'Referencias de entrega'),
    )),
)


class GuiaEnvioForm(forms.Form):
    archivo = forms.FileField(required=False, label='Imagen o PDF de la guía',
                              widget=forms.ClearableFileInput(attrs={'accept': '.pdf,.jpg,.jpeg,.png,.webp'}))
    cobro = forms.ChoiceField(label='Cobro de este envío', choices=(
        ('pedido', 'Según el pedido'), ('contraentrega', 'Contraentrega'),
        ('sin_recaudo', 'Sin recaudo por la transportadora'),
    ), initial='pedido')
    monto_recaudo = forms.DecimalField(label='Monto a recaudar', max_digits=14, decimal_places=2,
                                       min_value=0, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for _, grupo in GRUPOS:
            for nombre, etiqueta in grupo:
                opciones = {'label': etiqueta, 'required': False}
                if nombre.startswith('fecha_'):
                    campo = forms.DateField(**opciones, widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}))
                elif nombre in ('largo', 'ancho', 'alto', 'peso', 'valor_declarado'):
                    campo = forms.DecimalField(**opciones, min_value=0, max_digits=14, decimal_places=2)
                elif nombre == 'cantidad_paquetes':
                    campo = forms.IntegerField(**opciones, min_value=1, max_value=999)
                elif nombre in ('observaciones', 'referencias'):
                    campo = forms.CharField(**opciones, max_length=500, widget=forms.Textarea(attrs={'rows': 2}))
                else:
                    campo = forms.CharField(**opciones, max_length=180)
                self.fields[nombre] = campo
        for campo in self.fields.values():
            campo.widget.attrs['class'] = 'form-select' if isinstance(campo.widget, forms.Select) else 'form-control'

    @property
    def grupos(self):
        return [(titulo, [self[nombre] for nombre, _ in campos]) for titulo, campos in GRUPOS]

    def clean_archivo(self):
        archivo = self.cleaned_data.get('archivo')
        if archivo:
            validar_archivo(archivo, limite=MAX_GUIA)
        return archivo

    def clean(self):
        datos = super().clean()
        if datos.get('cobro') == 'contraentrega' and not datos.get('monto_recaudo'):
            self.add_error('monto_recaudo', 'Indica un monto a recaudar mayor que cero.')
        return datos

    def datos_guia(self):
        return {nombre: str(valor) for nombre, valor in self.cleaned_data.items()
                if nombre != 'archivo' and valor not in (None, '')
                and (nombre != 'monto_recaudo' or self.cleaned_data['cobro'] == 'contraentrega')}

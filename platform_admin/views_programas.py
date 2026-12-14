from django import forms
from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from accounts.models import CustomUser
from tenants.models import Empresa
from tenants.programas import Programa
from tenants.services import IdentidadDuplicada, crear_empresa_con_prueba

from .decorators import superadmin_required
from .forms import AdminUsuarioForm, generar_password_temporal


class ProgramaSelect(forms.Select):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        disponible = value in ('', Programa.GASTRONOMIA)
        if not disponible:
            label = f'{label} (próximamente)'
        opcion = super().create_option(name, value, label, selected, index, subindex, attrs)
        if not disponible:
            opcion['attrs']['disabled'] = True
        return opcion


class AltaProgramaForm(AdminUsuarioForm):
    programa = forms.ChoiceField(
        choices=[('', 'Selecciona un programa'), *Programa.choices],
        widget=ProgramaSelect(attrs={'class': 'form-select'}),
    )
    nit = forms.CharField(label='NIT', max_length=30)
    representante_legal = forms.CharField(label='Representante legal', max_length=150)
    field_order = ['programa', 'nit', 'representante_legal', 'admin_username', 'admin_email']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre in ('admin_first_name', 'admin_last_name', 'admin_telefono'):
            self.fields.pop(nombre)
        self.order_fields(self.field_order)

    def clean_programa(self):
        programa = self.cleaned_data['programa']
        if programa != Programa.GASTRONOMIA:
            raise forms.ValidationError('Este programa estará disponible en una próxima fase.')
        return programa


@superadmin_required
@require_http_methods(['GET', 'POST'])
def alta_programa(request):
    form = AltaProgramaForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        datos = form.cleaned_data
        empresa = Empresa(
            programa=datos['programa'], nit=datos['nit'],
            representante_legal=datos['representante_legal'],
            nombre_comercial=f"Negocio {datos['nit']}",
        )
        propietario = CustomUser(username=datos['admin_username'], email=datos['admin_email'])
        clave = generar_password_temporal()
        try:
            crear_empresa_con_prueba(empresa, propietario, clave, actor=request.user)
        except IdentidadDuplicada:
            form.add_error(None, 'El NIT, el correo o el usuario ya están registrados.')
        else:
            request.session['empresa_creada_credenciales'] = {
                'empresa_id': empresa.pk, 'username': propietario.username, 'password_temporal': clave,
            }
            messages.success(request, 'Empresa creada. El dueño puede completar la configuración al iniciar sesión.')
            return redirect('platform_admin:empresa_created', pk=empresa.pk)
    return render(request, 'platform_admin/alta_programa.html', {'form': form})

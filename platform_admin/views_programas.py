from django import forms
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from accounts.models import CustomUser
from tenants.models import Empresa
from tenants.programas import MODULOS_POR_PROGRAMA, Programa
from tenants.services import (
    IdentidadDuplicada, ProgramaNoDisponible, asignar_programa_empresa, crear_empresa_con_prueba,
)

from .decorators import superadmin_required
from .forms import AdminUsuarioForm, AsignarPlanForm, generar_password_temporal


class ProgramaSelect(forms.Select):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        disponible = value == '' or value in MODULOS_POR_PROGRAMA
        if not disponible:
            label = f'{label} (próximamente)'
        opcion = super().create_option(name, value, label, selected, index, subindex, attrs)
        if not disponible:
            opcion['attrs']['disabled'] = True
        return opcion


class SeleccionProgramaForm(forms.Form):
    programa = forms.ChoiceField(
        choices=[('', 'Selecciona un programa'), *Programa.choices],
        widget=ProgramaSelect(attrs={'class': 'form-select'}),
    )
    def clean_programa(self):
        programa = self.cleaned_data['programa']
        if programa not in MODULOS_POR_PROGRAMA:
            raise forms.ValidationError('Este programa estará disponible en una próxima fase.')
        return programa


class AltaProgramaForm(SeleccionProgramaForm, AdminUsuarioForm):
    nombre_comercial = forms.CharField(label='Nombre comercial', max_length=150, required=False)
    plan = AsignarPlanForm.base_fields['plan']
    nit = forms.CharField(label='NIT', max_length=30)
    representante_legal = forms.CharField(label='Representante legal', max_length=150)
    field_order = ['programa', 'nombre_comercial', 'nit', 'plan', 'representante_legal', 'admin_username', 'admin_email']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre in ('admin_first_name', 'admin_last_name', 'admin_telefono'):
            self.fields.pop(nombre)
        self.order_fields(self.field_order)
        ejemplos = {
            'nombre_comercial': 'Ej. El Fogón Paisa',
            'nit': 'Ej. 901234567',
            'admin_username': 'Ej. admin.empresa',
            'admin_email': 'Ej. acceso@empresa.com',
            'representante_legal': 'Ej. María Fernanda López',
        }
        for nombre, ejemplo in ejemplos.items():
            self.fields[nombre].widget.attrs.update({'class': 'form-control', 'placeholder': ejemplo})


@superadmin_required
@require_http_methods(['GET', 'POST'])
def alta_programa(request):
    form = AltaProgramaForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        datos = form.cleaned_data
        empresa = Empresa(
            programa=datos['programa'], nit=datos['nit'],
            representante_legal=datos['representante_legal'],
            nombre_comercial=datos['nombre_comercial'] or f"Negocio {datos['nit']}",
        )
        propietario = CustomUser(username=datos['admin_username'], email=datos['admin_email'])
        clave = generar_password_temporal()
        try:
            crear_empresa_con_prueba(empresa, propietario, clave, actor=request.user, plan=datos['plan'])
        except ProgramaNoDisponible:
            form.add_error('programa', 'Algún módulo de este programa no está disponible en el catálogo.')
        except IdentidadDuplicada:
            form.add_error(None, 'El NIT, el correo o el usuario ya están registrados.')
        else:
            request.session['empresa_creada_credenciales'] = {
                'empresa_id': empresa.pk, 'username': propietario.username, 'password_temporal': clave,
            }
            messages.success(request, 'Empresa creada. El dueño puede ingresar con su usuario.')
            return redirect('platform_admin:empresa_created', pk=empresa.pk)
    return render(request, 'platform_admin/alta_programa.html', {'form': form, 'seccion_activa': 'empresas'})


@superadmin_required
@require_http_methods(['GET', 'POST'])
def asignar_programa(request, pk):
    empresa = get_object_or_404(Empresa, pk=pk)
    form = SeleccionProgramaForm(
        request.POST if request.method == 'POST' else None, initial={'programa': empresa.programa},
    )
    if request.method == 'POST' and form.is_valid():
        try:
            asignar_programa_empresa(empresa, form.cleaned_data['programa'], request.user)
        except ProgramaNoDisponible:
            form.add_error('programa', 'Algún módulo de este programa no está disponible en el catálogo.')
        else:
            messages.success(request, 'Programa asignado correctamente.')
            return redirect('platform_admin:empresa_detail', pk=pk)
    return render(request, 'platform_admin/asignar_programa.html', {
        'form': form, 'empresa': empresa, 'seccion_activa': 'empresas',
    })

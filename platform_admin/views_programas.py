from django import forms
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from accounts.models import CustomUser
from tenants.models import Empresa, ModalidadComercial
from tenants.programas import COMERCIAL, MODALIDADES, PRODUCTOS, Programa
from tenants.services import (
    IdentidadDuplicada, ProgramaNoDisponible, asignar_programa_empresa, crear_empresa_con_prueba,
)

from .decorators import superadmin_required
from .forms import AdminUsuarioForm, AsignarPlanForm, generar_password_temporal


class ProgramaSelect(forms.Select):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        disponible = value in ('', COMERCIAL, Programa.GASTRONOMIA)
        if not disponible:
            label = f'{label} (próximamente)'
        opcion = super().create_option(name, value, label, selected, index, subindex, attrs)
        if not disponible:
            opcion['attrs']['disabled'] = True
        return opcion


class SeleccionProgramaForm(forms.Form):
    programa = forms.ChoiceField(
        choices=[('', 'Selecciona un programa'), *PRODUCTOS.items()],
        widget=ProgramaSelect(attrs={'class': 'form-select'}),
    )
    modalidad = forms.ChoiceField(
        label='Modalidad comercial', required=False,
        choices=[('', 'Selecciona una modalidad'), *((m.value, m.label) for m in MODALIDADES)],
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    def __init__(self, data=None, *args, **kwargs):
        # Formularios del panel anterior enviaban el código directamente.
        if data is not None and data.get('programa') in MODALIDADES and 'modalidad' not in data:
            data = data.copy()
            data['modalidad'] = data['programa']
            data['programa'] = COMERCIAL
        super().__init__(data, *args, **kwargs)

    def clean(self):
        datos = super().clean()
        programa = datos.get('programa')
        if programa == COMERCIAL:
            if not datos.get('modalidad'):
                self.add_error('modalidad', 'Selecciona la modalidad comercial.')
            else:
                datos['programa'] = datos['modalidad']
        elif programa == Programa.GASTRONOMIA:
            if datos.get('modalidad'):
                self.add_error('modalidad', 'GLT Gastro no admite modalidades comerciales.')
        elif programa:
            self.add_error('programa', 'Este programa estará disponible en una próxima fase.')
        return datos


class CambioProgramaForm(SeleccionProgramaForm):
    aplicar = forms.BooleanField(required=False, label='Añadir los módulos predeterminados de la modalidad')


class AltaProgramaForm(SeleccionProgramaForm, AdminUsuarioForm):
    nombre_comercial = forms.CharField(label='Nombre comercial', max_length=150, required=False)
    plan = AsignarPlanForm.base_fields['plan']
    nit = forms.CharField(label='NIT', max_length=30)
    representante_legal = forms.CharField(label='Representante legal', max_length=150)
    field_order = ['programa', 'modalidad', 'nombre_comercial', 'nit', 'plan', 'representante_legal', 'admin_username', 'admin_email']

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
    comercial = empresa.programa in MODALIDADES
    form = CambioProgramaForm(
        request.POST if request.method == 'POST' else None,
        initial={'programa': COMERCIAL if comercial else empresa.programa,
                 'modalidad': empresa.programa if comercial else '', 'aplicar': not comercial},
    )
    if request.method == 'POST' and form.is_valid():
        try:
            codigo = form.cleaned_data['programa']
            aplicar = (form.cleaned_data['aplicar'] or not comercial or codigo == Programa.GASTRONOMIA)
            asignar_programa_empresa(empresa, codigo, request.user, aplicar=aplicar)
        except ProgramaNoDisponible:
            form.add_error('programa', 'Algún módulo de este programa no está disponible en el catálogo.')
        else:
            messages.success(request, 'Programa asignado correctamente.')
            return redirect('platform_admin:empresa_detail', pk=pk)
    return render(request, 'platform_admin/asignar_programa.html', {
        'form': form, 'empresa': empresa, 'seccion_activa': 'empresas',
    })


@superadmin_required
@require_http_methods(['GET', 'POST'])
def modalidades(request):
    from django.core.exceptions import ValidationError
    from django.db import transaction
    from .comercial import CODIGOS, grupos, seleccion
    from .models import Modulo, RegistroAuditoria

    catalogo = list(Modulo.objects.filter(disponible=True, codigo__in=CODIGOS))
    codigo = request.POST.get('modalidad') if request.method == 'POST' else request.GET.get('modalidad', Programa.TIENDA)
    with transaction.atomic():
        plantilla = get_object_or_404(ModalidadComercial.objects.select_for_update(), pk=codigo, pk__in=MODALIDADES)
        activos = set(plantilla.modulos.values_list('pk', flat=True))
        if request.method == 'POST':
            try:
                elegidos = seleccion(request.POST, catalogo)
                if not elegidos:
                    raise ValidationError('Selecciona al menos un módulo.')
            except ValidationError as error:
                messages.error(request, error.messages[0])
            else:
                plantilla.modulos.set(elegidos)
                RegistroAuditoria.objects.create(
                    usuario=request.user, accion=f'Editó los módulos de {plantilla}',
                    modelo='tenants.ModalidadComercial', objeto_id=codigo,
                    valor_anterior={'modulos': sorted(activos)},
                    valor_nuevo={'modulos': sorted(m.pk for m in elegidos)},
                )
                messages.success(request, 'Plantilla actualizada. Las empresas existentes conservan sus módulos.')
                return redirect(f'{request.path}?modalidad={codigo}')
    return render(request, 'platform_admin/modalidades.html', {
        'plantilla': plantilla, 'opciones': MODALIDADES, 'grupos': grupos(catalogo),
        'activos_ids': activos, 'seccion_activa': 'empresas',
    })

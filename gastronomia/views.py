from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_safe

from core.modulos import requiere_modulo
from platform_admin.models import RegistroAuditoria
from security.privilegios import tiene_permiso
from tenants.models import Empresa

from .forms import ConfiguracionForm
from .models import ConfiguracionGastronomica


def empresa_autorizada(request, privilegio):
    empresa = getattr(request, 'empresa', None)
    if empresa is None or not tiene_permiso(request, privilegio):
        raise PermissionDenied
    return empresa


@login_required
@requiere_modulo('gastronomia')
@require_safe
def panel(request):
    empresa = empresa_autorizada(request, 'gastronomia.panel')
    config = ConfiguracionGastronomica.objects.filter(empresa=empresa).first()
    return render(request, 'gastronomia/panel.html', {'config': config, 'seccion_activa': 'gastronomia'})


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def configuracion(request):
    empresa = empresa_autorizada(request, 'gastronomia.configurar')
    config = ConfiguracionGastronomica.objects.filter(empresa=empresa).first()
    form = ConfiguracionForm(
        request.POST if request.method == 'POST' else None,
        initial={'modalidades': config.modalidades if config else []},
    )
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            Empresa.objects.select_for_update().get(pk=empresa.pk)
            config = ConfiguracionGastronomica.objects.filter(empresa=empresa).first()
            anteriores = config.modalidades if config else []
            nuevas = form.cleaned_data['modalidades']
            if set(anteriores) != set(nuevas):
                config, _ = ConfiguracionGastronomica.objects.update_or_create(
                    empresa=empresa, defaults={'modalidades': nuevas},
                )
                RegistroAuditoria.objects.create(
                    empresa=empresa, usuario=request.user, accion='Configuró las modalidades de Gastronomía',
                    modelo='gastronomia.ConfiguracionGastronomica', objeto_id=str(config.pk),
                    valor_anterior={'modalidades': anteriores}, valor_nuevo={'modalidades': nuevas},
                )
        messages.success(request, 'Modalidades guardadas.')
        return redirect('gastronomia:panel')
    return render(request, 'gastronomia/configuracion.html', {'form': form, 'seccion_activa': 'gastronomia'})

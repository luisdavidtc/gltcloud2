"""Expone a `templates/base.html` los mensajes de plataforma pendientes del
usuario (ver `platform_admin.models.MensajePlataforma`)."""

import hashlib


def mensajes_plataforma(request):
    user = getattr(request, 'user', None)
    empresa = getattr(request, 'empresa', None)
    if (
        user is None or not user.is_authenticated or user.is_superuser or empresa is None
        or getattr(request, 'modo_soporte', False)
        or request.method != 'GET'
        or request.headers.get('x-requested-with') == 'XMLHttpRequest'
    ):
        return {}
    from .models import MensajePlataforma
    pendientes = MensajePlataforma.pendientes_para(user, empresa, getattr(request, 'rol_en_empresa', None))
    if not pendientes:
        return {}
    clave = request.session.session_key or ''
    return {
        'avisos_pendientes': pendientes[:3],
        # Cambia en cada inicio de sesión: el aviso reaparece al volver a entrar.
        'avisos_sesion': hashlib.sha256(clave.encode()).hexdigest()[:12],
    }

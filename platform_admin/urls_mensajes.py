"""URLs públicas (usuarios de empresas) de los mensajes de plataforma, montadas en `/avisos/`."""

from django.urls import path

from . import views_mensajes

app_name = 'avisos'

urlpatterns = [
    path('<int:pk>/cerrar/', views_mensajes.mensaje_cerrar, name='cerrar'),
]

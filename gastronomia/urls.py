from django.urls import path

from . import views

app_name = 'gastronomia'

urlpatterns = [
    path('', views.panel, name='panel'),
    path('configuracion/', views.configuracion, name='configuracion'),
]

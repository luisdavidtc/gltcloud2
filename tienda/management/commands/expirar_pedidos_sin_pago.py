"""Cancela los pedidos con pago en línea que no se pagaron a tiempo y devuelve su stock.

Ya se ejecuta solo cada vez que alguien crea un pedido o abre uno, pero conviene
programarlo (cron / tarea programada) cada pocos minutos para que las reservas se
liberen aunque la tienda no tenga movimiento:

    */5 * * * *  cd /ruta/al/proyecto && python manage.py expirar_pedidos_sin_pago
"""

from django.core.management.base import BaseCommand

from tienda import services


class Command(BaseCommand):
    help = 'Cancela pedidos de pago en línea vencidos y libera su stock.'

    def handle(self, *args, **options):
        n = services.liberar_pedidos_vencidos()
        self.stdout.write(self.style.SUCCESS(f'Pedidos liberados: {n}'))

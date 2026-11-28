"""
Comando de gestión para crear los datos iniciales del ERP.

Crea:
- Un superusuario administrador por defecto (admin)
- Categorías de ejemplo (Smartphones, Accesorios, Repuestos)

Uso:
    python manage.py init_data
"""

import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from inventory.models import Category
from tenants.models import Empresa

User = get_user_model()


class Command(BaseCommand):
    help = 'Crea el superusuario administrador por defecto y categorías de ejemplo.'

    def handle(self, *args, **options):
        # --- Superusuario administrador ---
        if not User.objects.filter(username='admin').exists():
            password = os.environ.get('GLT_INITIAL_ADMIN_PASSWORD')
            if not password:
                raise CommandError('Define GLT_INITIAL_ADMIN_PASSWORD antes de crear el usuario admin.')
            User.objects.create_superuser(
                username='admin',
                email='admin@celulares-erp.com',
                password=password,
                first_name='Administrador',
                last_name='General',
                role=User.Roles.ADMIN,
            )
            self.stdout.write(self.style.SUCCESS('✔ Superusuario "admin" creado.'))
        else:
            self.stdout.write(self.style.WARNING('• El usuario "admin" ya existe; se omite.'))

        # --- Categorías de ejemplo ---
        # Desde la Entrega 1 del plan multiempresa, Category.empresa es
        # obligatorio. Se reutiliza la única Empresa existente (la crea la
        # migración de datos de inventory si todavía no existía ninguna);
        # este comando no decide por sí mismo cómo crear una Empresa nueva,
        # para no duplicar esa lógica (ver inventory/migrations/0003).
        empresa = Empresa.objects.order_by('id').first()
        if empresa is None:
            self.stdout.write(self.style.ERROR(
                '✘ No hay ninguna Empresa creada todavía. Corre "python manage.py migrate" '
                'primero (la migración de inventory crea la Empresa inicial automáticamente).'
            ))
            return

        categorias = [
            ('Smartphones', 'Teléfonos inteligentes de todas las marcas.'),
            ('Accesorios', 'Fundas, cargadores, audífonos y otros accesorios.'),
            ('Repuestos', 'Pantallas, baterías y componentes para reparación.'),
        ]
        creadas = 0
        for nombre, descripcion in categorias:
            categoria, creada = Category.objects.get_or_create(
                empresa=empresa,
                nombre=nombre,
                defaults={'descripcion': descripcion},
            )
            if creada:
                creadas += 1
        self.stdout.write(self.style.SUCCESS(f'✔ Categorías de ejemplo: {creadas} creadas, {len(categorias) - creadas} ya existían.'))

        self.stdout.write(self.style.SUCCESS('\n¡Datos iniciales cargados correctamente!'))

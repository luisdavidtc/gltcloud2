"""
Comando: python manage.py seed_roles_groups

Fase B del plan GLT ERP Cloud: crea (o actualiza) un `django.contrib.auth.models.Group`
por cada rol de `CustomUser.Roles`, con un conjunto de permisos base por
app/modelo, y sincroniza la membresía de cada usuario existente a su
Group correspondiente según su campo `role`.

Idempotente (usa `get_or_create`/`set` en vez de crear duplicados),
igual que `tenants seed_planes` y `platform_admin seed_modulos`.

Importante — qué SÍ y qué NO cambia esto:
- SÍ dejan populados los `Group`/`Permission` de Django, listos para
  usarse en el admin de Django (`/admin/`) si algún usuario llega a
  tener `is_staff=True`: ahí el framework de permisos de Django ya
  gobierna automáticamente qué puede ver/editar cada uno según su Group.
- NO cambia ninguna vista del ERP ni el mecanismo de autorización que
  ya usan (`accounts.decorators.role_required`, basado en comparar
  `request.user.role` contra una lista de roles permitidos por vista).
  Ese mecanismo sigue siendo la autoridad real dentro del ERP; los
  Groups de este comando son la capa formal de permisos de Django que
  pedía el plan ("usando el sistema de permisos de Django"), pensada
  para complementar -no reemplazar- el control de acceso actual sin
  arriesgar romperlo.

Los permisos por rol son un punto de partida razonable, ajustable
después desde /admin/auth/group/ sin tener que volver a correr este
comando (no lo sobrescribe si ya se ajustó a mano: usa `get_or_create`
para el Group, pero SÍ reemplaza el set de permisos en cada corrida,
así que si personalizas un Group a mano, no vuelvas a correr este
comando para ese rol sin revisar el mapeo de abajo primero).
"""

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

from accounts.models import CustomUser

# Mapeo rol -> [(app_label, modelo, [acciones])]. Acciones: add, change,
# delete, view (los 4 permisos que Django crea automáticamente por
# modelo). No incluye modelos de `tenants`/`platform_admin` (eso es
# exclusivo del Superadministrador, fuera de lo que un rol de empresa
# puede tocar) ni de `reports` (no tiene modelos propios, es de solo
# consulta sobre los demás).
PERMISOS_POR_ROL = {
    CustomUser.Roles.ADMIN: [
        ('inventory', 'product', ['add', 'change', 'delete', 'view']),
        ('inventory', 'category', ['add', 'change', 'delete', 'view']),
        ('clients', 'client', ['add', 'change', 'delete', 'view']),
        ('providers', 'proveedor', ['add', 'change', 'delete', 'view']),
        ('sales', 'sale', ['add', 'change', 'delete', 'view']),
        ('sales', 'saleitem', ['add', 'change', 'delete', 'view']),
        ('cashregister', 'cashsession', ['add', 'change', 'delete', 'view']),
        ('cashregister', 'cashmovement', ['add', 'change', 'delete', 'view']),
        ('repairs', 'repairorder', ['add', 'change', 'delete', 'view']),
        ('repairs', 'repairpart', ['add', 'change', 'delete', 'view']),
        ('repairs', 'repairevidence', ['add', 'change', 'delete', 'view']),
    ],
    CustomUser.Roles.GERENTE: [
        ('inventory', 'product', ['view', 'change']),
        ('inventory', 'category', ['view', 'change']),
        ('clients', 'client', ['view', 'change']),
        ('providers', 'proveedor', ['view', 'change']),
        ('sales', 'sale', ['view']),
        ('cashregister', 'cashsession', ['view']),
        ('repairs', 'repairorder', ['view', 'change']),
    ],
    CustomUser.Roles.VENDEDOR: [
        ('inventory', 'product', ['view']),
        ('clients', 'client', ['add', 'change', 'view']),
        ('sales', 'sale', ['add', 'view']),
        ('sales', 'saleitem', ['add', 'view']),
    ],
    CustomUser.Roles.TECNICO: [
        ('clients', 'client', ['view']),
        ('inventory', 'product', ['view']),
        ('repairs', 'repairorder', ['add', 'change', 'view']),
        ('repairs', 'repairpart', ['add', 'change', 'view']),
        ('repairs', 'repairevidence', ['add', 'view']),
    ],
    CustomUser.Roles.COMPRAS: [
        ('providers', 'proveedor', ['add', 'change', 'view']),
        ('inventory', 'product', ['view', 'change']),
        ('inventory', 'category', ['view']),
    ],
    CustomUser.Roles.CAJERO: [
        ('cashregister', 'cashsession', ['add', 'view']),
        ('cashregister', 'cashmovement', ['add', 'view']),
        ('sales', 'sale', ['view']),
    ],
    CustomUser.Roles.INVENTARIO: [
        ('inventory', 'product', ['add', 'change', 'delete', 'view']),
        ('inventory', 'category', ['add', 'change', 'delete', 'view']),
    ],
    CustomUser.Roles.CONTADOR: [
        ('sales', 'sale', ['view']),
        ('cashregister', 'cashsession', ['view']),
        ('cashregister', 'cashmovement', ['view']),
        ('providers', 'proveedor', ['view']),
    ],
}


class Command(BaseCommand):
    help = 'Crea/actualiza un Group de Django por rol (con permisos base) y sincroniza la membresía de los usuarios existentes.'

    def handle(self, *args, **options):
        for rol, mapeo_modelos in PERMISOS_POR_ROL.items():
            nombre_group = f'Rol: {rol.label}'
            group, creado = Group.objects.get_or_create(name=nombre_group)

            permisos = []
            for app_label, modelo, acciones in mapeo_modelos:
                for accion in acciones:
                    codename = f'{accion}_{modelo}'
                    try:
                        permiso = Permission.objects.get(
                            content_type__app_label=app_label, codename=codename,
                        )
                        permisos.append(permiso)
                    except Permission.DoesNotExist:
                        self.stdout.write(self.style.WARNING(
                            f'  Permiso "{codename}" de "{app_label}" no existe todavía '
                            f'(¿faltó correr migrate?) — se omite.'
                        ))

            group.permissions.set(permisos)
            accion_txt = 'creado' if creado else 'actualizado'
            self.stdout.write(self.style.SUCCESS(
                f'Group "{nombre_group}" {accion_txt} con {len(permisos)} permiso(s).'
            ))

        # Sincroniza la membresía de cada usuario existente a su Group
        # correspondiente según su campo `role` (no toca is_staff/is_superuser).
        actualizados = 0
        for usuario in CustomUser.objects.exclude(role__isnull=True):
            nombre_group = f'Rol: {usuario.get_role_display()}'
            try:
                group = Group.objects.get(name=nombre_group)
            except Group.DoesNotExist:
                continue
            usuario.groups.add(group)
            actualizados += 1
        self.stdout.write(self.style.SUCCESS(f'Membresía de grupo sincronizada para {actualizados} usuario(s).'))

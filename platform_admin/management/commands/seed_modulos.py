"""
Comando: python manage.py seed_modulos [--activar-en-empresas]

Crea (o actualiza) el catálogo de módulos listado en el plan GLT ERP
Cloud. Idempotente (usa update_or_create por `codigo`), igual que
`tenants seed_planes`.

Por defecto NO activa ningún módulo para ninguna empresa — eso sigue
siendo, como hasta ahora, una decisión del Superadministrador (Fase C):
este comando solo llena el catálogo del que se elige. Ese fue
justamente el hueco que dejó sin ver el módulo Contabilidad en el menú
durante meses: `contabilidad` llevaba tiempo en `MODULOS_BASE` (el
catálogo `Modulo` existía), pero como nada creaba la fila `EmpresaModulo`
correspondiente, el menú (que se arma a partir de `EmpresaModulo`, ver
`core/modulos.py`) nunca lo mostraba. Eso ya se corrigió puntualmente
para Contabilidad con la migración de datos
`platform_admin/migrations/0004_activar_contabilidad_para_todas_las_empresas.py`
— pero el mismo hueco le pasaría a cualquier módulo nuevo que se
agregue después a `MODULOS_BASE`.

Por eso este comando ahora acepta `--activar-en-empresas`: si se pasa,
cualquier módulo del catálogo que ninguna empresa tenga aún configurado
en `EmpresaModulo` se activa de una vez para todas las empresas
existentes — igual que ya se hizo a mano para Compras
(`0003_activar_compras_para_todas_las_empresas`) y Contabilidad
(`0004_...`), pero sin tener que escribir una migración de datos nueva
cada vez. Un módulo que alguna empresa ya tiene configurado (activo o
inactivo — el Superadministrador ya tomó una decisión sobre él) nunca
se toca, con o sin la bandera: este comando solo rellena el vacío de
"nadie lo ha configurado todavía", no cambia decisiones existentes.

Sin la bandera, el comportamiento es exactamente el de siempre: solo
catálogo, cero cambios en `EmpresaModulo`.
"""

from django.core.management.base import BaseCommand

from platform_admin.models import EmpresaModulo, Modulo

MODULOS_BASE = [
    ('inventario', 'Inventario', 'bi-box-seam'),
    ('compras', 'Compras', 'bi-cart-plus'),
    ('ventas', 'Ventas', 'bi-cart-check'),
    ('caja', 'Caja', 'bi-cash-coin'),
    ('clientes', 'Clientes', 'bi-people'),
    ('proveedores', 'Proveedores', 'bi-truck'),
    ('creditos', 'Créditos', 'bi-credit-card'),
    ('reparaciones', 'Reparaciones', 'bi-tools'),
    ('crm', 'CRM', 'bi-diagram-3'),
    ('contabilidad', 'Contabilidad', 'bi-calculator'),
    ('restaurante', 'Restaurante', 'bi-cup-hot'),
    ('mobile', 'Mobile', 'bi-phone'),
    ('retail', 'Retail', 'bi-shop'),
    ('food', 'Food', 'bi-egg-fried'),
    ('produccion', 'Producción', 'bi-gear'),
    ('nomina', 'Nómina', 'bi-people-fill'),
    ('api', 'API', 'bi-code-slash'),
    ('reportes', 'Reportes', 'bi-graph-up'),
    ('cotizaciones', 'Cotizaciones', 'bi-file-earmark-text'),
    ('tienda_online', 'Tienda Online', 'bi-shop-window'),
    ('domicilios_glt', 'Domicilios GLT', 'bi-truck'),
    # Modo municipal (GLT Cloud Municipal): al activarlo, el menú muestra Gestión
    # Municipal en lugar de Ventas/POS/Inventario/Tienda (ver municipal/README).
    ('gestion_municipal', 'Gestión Municipal', 'bi-bank2'),
]

# Módulos que NUNCA se activan solos con --activar-en-empresas: los enciende
# únicamente el Superadministrador, empresa por empresa.
MODULOS_SOLO_MANUALES = {'creditos', 'tienda_online', 'domicilios_glt', 'gestion_municipal'}


class Command(BaseCommand):
    help = (
        'Crea o actualiza el catálogo de módulos del ERP. Por defecto no '
        'activa módulos para ninguna empresa; con --activar-en-empresas, '
        'activa automáticamente para todas las empresas cualquier módulo '
        'que ninguna empresa tenga aún configurado en EmpresaModulo.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--activar-en-empresas',
            action='store_true',
            dest='activar_en_empresas',
            help=(
                'Además de sembrar el catálogo, activa en EmpresaModulo '
                '(para todas las empresas) cualquier módulo que ninguna '
                'empresa tenga configurado todavía. No toca módulos que '
                'ya estén configurados (activos o inactivos) para alguna '
                'empresa.'
            ),
        )

    def handle(self, *args, **options):
        modulos = []
        for orden, (codigo, nombre, icono) in enumerate(MODULOS_BASE):
            modulo, creado = Modulo.objects.update_or_create(
                codigo=codigo,
                defaults={'nombre': nombre, 'icono': icono, 'orden': orden},
            )
            modulos.append(modulo)
            accion = 'creado' if creado else 'ya existía (actualizado)'
            self.stdout.write(self.style.SUCCESS(f'Módulo "{modulo}" {accion}.'))

        if options['activar_en_empresas']:
            self._activar_modulos_sin_configurar(modulos)

    def _activar_modulos_sin_configurar(self, modulos):
        from tenants.models import Empresa

        empresas = list(Empresa.objects.all())
        if not empresas:
            self.stdout.write(self.style.WARNING(
                'No hay empresas registradas todavía; nada que activar.'
            ))
            return

        for modulo in modulos:
            if modulo.codigo in MODULOS_SOLO_MANUALES:
                continue
            ya_configurado = EmpresaModulo.objects.filter(modulo=modulo).exists()
            if ya_configurado:
                continue

            EmpresaModulo.objects.bulk_create([
                EmpresaModulo(empresa=empresa, modulo=modulo, activo=True)
                for empresa in empresas
            ])
            self.stdout.write(self.style.SUCCESS(
                f'Módulo "{modulo}" activado para {len(empresas)} empresa(s) '
                '(ninguna lo tenía configurado).'
            ))

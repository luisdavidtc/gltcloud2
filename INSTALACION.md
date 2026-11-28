# Servicio Técnico completo — Equipos, Garantías e Historial

## Archivos a copiar

| Origen | Destino en el proyecto |
|--------|------------------------|
| `repairs/models.py` | `repairs/models.py` |
| `repairs/forms.py` | `repairs/forms.py` |
| `repairs/views.py` | `repairs/views.py` |
| `repairs/urls.py` | `repairs/urls.py` |
| `repairs/migrations/0010_equipos_garantias_historial.py` | `repairs/migrations/` |
| `templates/repairs/equipo_*.html` | `templates/repairs/` |
| `templates/repairs/garantia_*.html` | `templates/repairs/` |
| `templates/repairs/historial_list.html` | `templates/repairs/` |
| `templates/base.html` | `templates/base.html` (solo el menú de Servicio Técnico) |

## Migración

```bash
python manage.py migrate repairs
```

## Qué se entregó

### Órdenes (ya existían — mejoradas)
- Estado **Cancelado** y transiciones válidas
- Historial de intervenciones al cambiar estado
- FK opcional a **Equipo registrado**
- Sincronización del estado del equipo al avanzar/cancelar/entregar

### Equipos (nuevo)
- CRUD completo (`/servicio/equipos/`)
- Validación anti-duplicado de serie e IMEI por empresa
- Detalle con órdenes y garantías vinculadas
- Acciones: nueva orden y nueva garantía desde el equipo

### Garantías de servicio (nuevo)
- CRUD + reclamos / aprobar / rechazar / anular
- Alertas de por vencer (30 días) y vencidas
- Vínculo con cliente, equipo, orden y venta
- Coexiste con `sales.GarantiaVenta` (garantías de producto vendido)

### Historial
- Listado unificado de intervenciones de todas las órdenes

### Menú
- Equipos, Garantías e Historial dejan de ser "Próximamente" y apuntan a rutas reales

## Integraciones existentes reutilizadas
- Facturación de órdenes → Ventas + Caja (`RepairOrder.facturar`)
- Descuento de stock al agregar repuestos
- Multiempresa por `empresa` en todos los modelos nuevos
- Roles `admin`, `tecnico`, `vendedor` + módulo `reparaciones`

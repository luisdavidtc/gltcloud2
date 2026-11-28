"""
Modelos de la app `reports`.

Vacío a propósito, siguiendo el mismo criterio que `core` (ver
core/models.py): `reports` es un módulo de **consulta y agregación**
sobre datos que ya existen en otras apps (Sale/SaleItem, Product,
Client, Proveedor, CashSession/CashMovement, RepairOrder). No
introduce entidades propias ni duplica los modelos existentes; toda
su lógica vive en `services.py` (consultas) y `pdf.py` (exportación),
reutilizando siempre el modelo original como única fuente de verdad.
"""

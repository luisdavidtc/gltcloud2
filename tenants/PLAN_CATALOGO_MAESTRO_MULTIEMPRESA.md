# Catálogo maestro compartido + multiempresa avanzada — Plan técnico (v2)

**Estado: plan sometido a tu validación. No se modificó ningún archivo
de código todavía.** Continúa `tenants/PLAN_GLT_ERP_CLOUD.md` (Fases
A-K) con las Fases **L, M, N, Ñ, O**. Esta v2 incorpora tus ajustes del
28-08: `Category` resuelta, compras centralizadas con transferencia
real (no copia de stock), y aclaración de permisos de empresa activa.

---

## 0. Modelos finales (resumen ejecutivo)

| Modelo | Qué es | Nuevo/cambia |
|---|---|---|
| `Empresa.es_principal` | Marca cuál empresa es la principal (solo una a la vez) | Campo nuevo |
| `EmpresaAcceso` | Qué usuario puede ver qué empresa además de la suya | Modelo nuevo |
| `Product` | Maestro compartido: nombre, categoría, código, descripción, marca, modelo, imagen, IVA/impoconsumo | Pierde stock/precios/costo |
| `ProductoEmpresa` | Stock, stock_mínimo, precio_compra, precio_venta, costo_promedio — **por producto y por empresa** | Modelo nuevo |
| `Category` | Maestro compartido (mismo patrón que `Product`) | Pierde exclusividad por empresa |
| `CategoriaEmpresa` | Disponibilidad de una categoría por empresa (sin datos económicos) | Modelo nuevo |
| `Client` | Maestro compartido (datos de identidad: nombre/razón social, documento, contacto) | Pierde exclusividad por empresa |
| `ClienteEmpresa` | Disponibilidad + futuros datos operativos propios (cupo de crédito, etc.) por empresa | Modelo nuevo |
| `Proveedor` | Maestro compartido | Pierde exclusividad por empresa |
| `ProveedorEmpresa` | Disponibilidad + futuros datos operativos propios por empresa | Modelo nuevo |
| `TransferenciaInventario` | Movimiento real de stock entre dos empresas, con trazabilidad completa | Modelo nuevo |

Los cuatro maestros (`Product`, `Category`, `Client`, `Proveedor`)
comparten exactamente el mismo patrón: un campo `alcance`
(`propio`/`seleccionadas`/`todas`) + una tabla `*Empresa` de
disponibilidad. Esto es deliberado — un solo patrón mental para las
cuatro cosas, en vez de un caso especial por modelo.

---

## 1. Productos y precios (tu punto 1)

Confirmado tal cual lo pediste. `Product` conserva únicamente lo que
es igual sin importar quién lo venda: nombre, categoría, código,
código de barras, descripción, marca, modelo, imagen, clasificación de
IVA/impoconsumo (ver nota de asunción abajo). Todo lo operativo se
mueve a `ProductoEmpresa`:

```python
# inventory/models.py
class ProductoEmpresa(models.Model):
    producto = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='disponibilidad')
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='productos_disponibles')
    activo = models.BooleanField('Activo en esta empresa', default=True)

    stock = models.PositiveIntegerField(default=0)
    stock_minimo = models.PositiveIntegerField(default=0)
    precio_compra = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    precio_venta = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    costo_promedio = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    fecha_habilitado = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('producto', 'empresa')]
```

**Asunción que mantengo (no la cambiaste explícitamente)**: IVA e
impoconsumo se quedan en `Product` (compartidos), porque son una
característica fiscal del producto en sí, no algo que cada sucursal
redefina. Si en la práctica una misma referencia debe tributar distinto
según la empresa que la vende, avísame y lo muevo a `ProductoEmpresa`
antes de programar la Fase N — es un cambio de una línea en el diseño,
pero prefiero confirmarlo antes de escribir la migración.

`Product.para_empresa(empresa)` sigue siendo el único punto de acceso
a stock/precio/costo desde el resto del código (ventas, compras,
reportes, tickets) — ver sección 8 (Fase N) para el barrido completo
de dónde se usa.

---

## 2. Productos compartidos: las tres opciones (tu punto 2)

```python
class Alcance(models.TextChoices):
    PROPIO = 'propio', 'Solo esta empresa'
    SELECCIONADAS = 'seleccionadas', 'Empresas seleccionadas'
    TODAS = 'todas', 'Todas las empresas'
```

Mismo campo en `Product`, `Category`, `Client` y `Proveedor`.

**Flujo del formulario cuando la empresa principal elige
"Empresas seleccionadas"** (aplica a los 4 maestros, con precio/stock
inicial solo en el caso de `Product`):

1. Checkboxes con las empresas de `empresas_accesibles` de quien está
   creando el registro (nunca una lista abierta de todas las empresas
   del sistema — ver sección 9, Seguridad).
2. Para `Product` específicamente: al marcar una empresa aparece una
   fila editable con **Stock inicial**, **Precio de compra**, **Precio
   de venta** para esa empresa — se guarda una `ProductoEmpresa` por
   cada fila. Para `Category`/`Client`/`Proveedor` no hay esos campos
   (no tienen datos económicos), solo se crea la fila de disponibilidad
   (`activo=True`).
3. Si se elige "Todas las empresas": la tabla de distribución se
   completa igual, con una fila por cada empresa activa del sistema en
   ese momento (stock 0 / precio en 0 por defecto, editable antes de
   guardar). Una empresa nueva que se cree después queda habilitada
   automáticamente (ver señal `post_save` en sección 8.4), con stock 0
   hasta que reciba inventario por compra o transferencia.

---

## 3. Compras centralizadas y transferencias (tu punto 3)

Este es el diseño completo, documentado antes de tocar código, tal
como pediste.

### 3.1 Decisión de fondo: transferencia REAL, no copia de stock

La compra de 100 unidades **entra completa al stock de la empresa que
realmente compró** (`Compra.empresa`, patrón ya existente — la compra
queda registrada ahí, con el costo real pagado). Repartir hacia otras
empresas es un segundo paso, explícito, que **resta de quien reparte y
suma a quien recibe** — nunca "aparece" stock de la nada en la
sucursal.

Ejemplo del caso que planteaste (compra de 100, Principal reparte):

1. Se confirma la compra normal → `ProductoEmpresa(Producto, Principal).stock += 100`, costo_promedio de Principal se recalcula con el algoritmo que ya usa el módulo de Compras hoy (sin cambios en esa lógica).
2. En el mismo flujo de confirmación (mismo formulario de compra, no una pantalla aparte), la empresa principal puede definir una distribución: Principal se queda con 40, y reparte 30/20/10 a Bogotá/Medellín/Cúcuta.
3. Por cada destino se crea una `TransferenciaInventario` que, al aplicarse:
   - Resta la cantidad de `ProductoEmpresa(Producto, Principal).stock` (que ya tenía las 100 completas del paso 1).
   - Suma esa cantidad a `ProductoEmpresa(Producto, destino).stock` (creando la fila si esa empresa todavía no tenía disponibilidad de ese producto — solo si el producto ya estaba compartido con ella; si no lo estaba, la transferencia se rechaza, ver 3.4).
   - El costo con el que entra en el destino es el costo unitario real de esa compra (no el costo_promedio de Principal si ya tenía stock previo mezclado — se guarda explícito en la transferencia para que quede trazable cuál costo llegó a cada sucursal).
   - El destino recalcula su propio `costo_promedio` ponderando lo que ya tenía + lo recién llegado, con el mismo algoritmo de promedio ponderado que ya usa Compras.
4. Al final: Principal queda con 40 (100 - 60 repartidas), Bogotá +30, Medellín +20, Cúcuta +10 — la suma siempre cuadra, nunca se "clona" cantidad.

Todo el paso 1-3 ocurre en **una sola transacción atómica**: si algo
falla a mitad de camino (por ejemplo, una de las 4 empresas no tiene
el producto habilitado), la compra completa se revierte, nunca queda
a medias con solo algunas transferencias aplicadas.

### 3.2 Modelo

```python
# inventory/models.py (o purchases/models.py — a definir en implementación,
# probablemente inventory porque el movimiento es de inventario, no de compra en sí)
class TransferenciaInventario(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente'
        COMPLETADA = 'completada', 'Completada'
        CANCELADA = 'cancelada', 'Cancelada'

    producto = models.ForeignKey('inventory.Product', on_delete=models.PROTECT, related_name='transferencias')
    empresa_origen = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT, related_name='transferencias_enviadas')
    empresa_destino = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT, related_name='transferencias_recibidas')
    cantidad = models.PositiveIntegerField()
    costo_unitario = models.DecimalField(max_digits=12, decimal_places=2)
    compra_origen = models.ForeignKey('purchases.Purchase', on_delete=models.SET_NULL, null=True, blank=True, related_name='transferencias')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='transferencias_realizadas')
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.COMPLETADA)
    observaciones = models.TextField(blank=True)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Transferencia de inventario'
        ordering = ['-fecha']
```

Trae los 8 datos que pediste: origen, destino, producto, cantidad,
costo, usuario, fecha, estado — más `compra_origen` (opcional, para
saber si nació de un reparto de compra o de una transferencia manual
posterior) y `observaciones`.

### 3.3 ¿Por qué `estado` por defecto queda `COMPLETADA` y no `PENDIENTE`?

Porque quien decide y ejecuta el reparto es la propia empresa
principal (única que tiene permiso para repartir, sección 6) en el
mismo instante de confirmar la compra — no tiene sentido pedirle
aprobación a sí misma. El campo `estado` queda preparado para un caso
distinto y futuro: una transferencia manual, fuera del flujo de una
compra (por ejemplo, mover stock sobrante de una sucursal a otra),
donde sí podría tener sentido un paso `PENDIENTE → COMPLETADA/CANCELADA`
con confirmación de la empresa receptora. **Esa variante manual no
está incluida en esta fase** — si la quieres ya, dímelo y la
diseñamos como Ñ.2-b antes de programar Ñ.

### 3.4 Reglas de negocio (backend, no solo formulario)

1. La suma de las cantidades repartidas nunca puede superar la
   cantidad comprada (se valida antes de confirmar, con un mensaje
   claro si no cuadra).
2. Solo se puede transferir hacia una empresa donde el producto ya
   esté habilitado (tiene `ProductoEmpresa`, aunque sea con stock 0) —
   si el destino nunca fue incluido en el alcance del producto, la
   transferencia se rechaza; el formulario de reparto solo ofrece
   como destino las empresas que ya tienen el producto disponible.
3. Solo la empresa principal puede iniciar una transferencia (mismo
   permiso que compartir el maestro, sección 6).
4. Todo transcurre en una transacción atómica junto con la compra;
   nunca queda una transferencia aplicada sin su compra, ni viceversa.

### 3.5 Checklist de validación (Fase Ñ)
1. Comprar 100, repartir 40/30/20/10 → cada empresa termina con
   exactamente esa cantidad; la suma de los 4 stocks nuevos es 100.
2. Intentar repartir más de lo comprado (ej. 40+30+20+20=110) →
   rechazado con mensaje claro, la compra no se confirma a medias.
3. Intentar transferir a una empresa donde el producto no está
   habilitado → rechazado, no aparece como opción en el formulario ni
   se acepta si se fuerza por URL/POST directo.
4. El costo_promedio de cada sucursal receptora queda coherente con lo
   que ya tenía + lo recién llegado (probado con una sucursal que ya
   tenía stock previo a un costo distinto).

---

## 4. Categorías (tu punto 4)

**Recomendación: opción B, aplicando exactamente el mismo patrón que
`Product`** — no un caso especial, sino el mismo mecanismo de
alcance + tabla de disponibilidad, sin datos económicos:

```python
# inventory/models.py
class CategoriaEmpresa(models.Model):
    categoria = models.ForeignKey(Category, on_delete=models.CASCADE, related_name='disponibilidad')
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='categorias_disponibles')
    activo = models.BooleanField(default=True)
    fecha_habilitado = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('categoria', 'empresa')]
```

`Category` gana el mismo campo `alcance` que `Product`.

**Por qué no la opción A (categoría 100% global sin control por
empresa)**: perdería la posibilidad de que una sucursal tenga sus
propias categorías internas sin compartirlas (ej. una categoría
"Reparaciones internas" que solo usa Cúcuta) — sería un retroceso
frente a lo que ya existe hoy (cada empresa gestiona sus categorías
libremente).

**La regla que evita el problema exacto que señalaste** ("que un
producto compartido termine apuntando a una categoría que otra empresa
no pueda consultar"): al compartir un producto con una empresa
(alcance `seleccionadas` o `todas`), el sistema **valida que la
categoría de ese producto también esté disponible en esas mismas
empresas** — si no lo está, dos caminos posibles, y prefiero que
elijas cuál antes de programar la Fase N:

- **Opción recomendada**: se comparte automáticamente la categoría con
  esas mismas empresas en el mismo paso (cascada silenciosa,
  transparente para quien está compartiendo el producto).
- **Alternativa más estricta**: el formulario bloquea el guardado y
  pide primero compartir la categoría manualmente, con un aviso claro
  de qué categoría falta.

Mi recomendación es la primera (cascada automática) porque es menos
fricción y el resultado final es el mismo — nadie necesita acordarse
de compartir la categoría por separado cada vez. Confírmame si
prefieres la alternativa estricta.

---

## 5. Clientes y proveedores (tu punto 5)

Confirmado tal cual el diseño anterior — `ClienteEmpresa` y
`ProveedorEmpresa` como tabla de disponibilidad (`activo`, sin datos
económicos por ahora), con espacio para agregar campos operativos
propios por empresa más adelante (ej. cupo de crédito de un cliente,
condiciones de pago de un proveedor) sin tocar el maestro:

```python
class ClienteEmpresa(models.Model):
    cliente = models.ForeignKey(Client, on_delete=models.CASCADE, related_name='disponibilidad')
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='clientes_disponibles')
    activo = models.BooleanField(default=True)
    fecha_habilitado = models.DateTimeField(auto_now_add=True)
    class Meta:
        unique_together = [('cliente', 'empresa')]

class ProveedorEmpresa(models.Model):
    proveedor = models.ForeignKey(Proveedor, on_delete=models.CASCADE, related_name='disponibilidad')
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='proveedores_disponibles')
    activo = models.BooleanField(default=True)
    fecha_habilitado = models.DateTimeField(auto_now_add=True)
    class Meta:
        unique_together = [('proveedor', 'empresa')]
```

El dato "maestro" (nombre/razón social, documento, contacto) es el
mismo para todas las empresas que lo tengan habilitado — si una
empresa necesita, por ejemplo, una dirección de entrega distinta para
el mismo cliente, ese campo se agrega a `ClienteEmpresa` cuando surja
la necesidad real, sin tocar esta fase.

---

## 6. Empresa principal vs. sucursales — permisos (tu punto 6)

Regla única, aplicada igual a los 4 maestros y a las transferencias:

| Acción | Empresa principal | Sucursal |
|---|---|---|
| Crear registro propio (`alcance=propio`) | ✅ | ✅ |
| Compartir con "Empresas seleccionadas" | ✅ | ❌ |
| Compartir con "Todas las empresas" | ✅ | ❌ |
| Usar un maestro ya compartido con ella | ✅ | ✅ |
| Editar el maestro de un registro ya compartido | ✅ | ❌ (puede editar sus propios `ProductoEmpresa`/etc.: su stock, su precio) |
| Iniciar una transferencia de inventario | ✅ | ❌ |
| Administrar `EmpresaAcceso` (ver sección 7) | Según se resuelva en 7 | ❌ |

Se aplica siempre en el backend (formularios y vistas verifican
`request.empresa.es_principal`, nunca solo se oculta con CSS/JS — ver
sección 9), nunca solo ocultando el botón.

---

## 7. Empresa activa — quién autoriza el acceso (tu punto 7, con una aclaración necesaria)

Confirmado: `EmpresaAcceso` + `empresa_activa_id` en sesión, el usuario
siempre inicia en su empresa principal.

Hay un matiz entre dos frases tuyas que quiero resolver antes de
programar, porque cambian quién tiene el botón:

- Punto 6 dice que la Empresa Principal puede "administrar accesos
  multiempresa".
- Punto 7 dice que el usuario cambia "únicamente entre las empresas
  que el **Superadministrador** le haya autorizado".

**Propuesta de resolución (dos niveles, no se contradicen)**:

1. El **Superadministrador de la plataforma** (el único que hoy crea y
   administra empresas, Fase C) es quien decide qué empresas
   pertenecen al mismo grupo multiempresa (ej. vincula Bogotá,
   Medellín y Cúcuta a la Empresa Principal). Esto se hace desde el
   panel `/superadmin/` ya existente.
2. Una vez vinculadas, la **Empresa Principal** (sus propios usuarios
   administradores) decide cuáles de **sus propios empleados** pueden
   cambiar entre esas empresas ya vinculadas — sin tener que pasarle
   cada caso al Superadministrador. Esto se hace desde
   `accounts:user_list`/`user_update` (la pantalla de Usuarios que ya
   existe), agregando ahí la selección de `EmpresaAcceso` para ese
   usuario, limitada a las empresas que el Superadministrador ya
   vinculó al grupo.

Así "el Superadministrador autoriza" (el vínculo entre empresas existe
o no) y "la Empresa Principal administra accesos" (qué usuario de su
propio equipo puede usar ese vínculo) son ciertas a la vez, cada una
en su nivel. Confírmame si es la lectura correcta o si preferías que
sea 100% el Superadministrador quien asigne usuario por usuario sin
intervención de la Empresa Principal.

---

## 8. Fases de implementación

### Fase L — Empresa principal + acceso multiempresa + empresa activa
Sin cambios respecto a la v1 del plan: `Empresa.es_principal`,
`EmpresaAcceso`, sesión `empresa_activa_id`, middleware, selector en
`base.html`. Ver sección 7 para el ajuste de quién administra qué.
**Riesgo: bajo.**

### Fase M — Reportes con selector de empresa
Sin cambios respecto a la v1: `?empresa=<id|todas>`, siempre acotado a
`empresas_accesibles`, nunca `Empresa.objects.all()`. **Riesgo: bajo.**

### Fase N — Catálogo maestro (Product, Category, Client, Proveedor)
Ahora incluye explícitamente `Category`/`CategoriaEmpresa` (sección 4)
además de lo ya definido para Product/Client/Proveedor.

**Migración (3 pasos, mismo patrón que Entregas 1-2 y Fase D):**
1. `CreateModel` de `ProductoEmpresa`, `CategoriaEmpresa`,
   `ClienteEmpresa`, `ProveedorEmpresa` + `AddField alcance` (default
   `propio`) en los 4 maestros. Cero riesgo — tablas nuevas.
2. Backfill (`RunPython`): por cada fila existente de los 4 maestros,
   crear su fila de disponibilidad para su `empresa` actual, copiando
   stock/precios/costo en el caso de `Product`. Se valida (conteo
   antes de continuar) que el 100% de las filas existentes tengan su
   disponibilidad creada.
3. **Migración separada**, aplicada solo tras confirmar el paso 2 en
   tu entorno real: `RemoveField` de `stock`, `stock_minimo`,
   `precio_compra`, `precio_venta` en `Product`. Nunca en el mismo
   paso que el backfill.

**Barrido de código** (todo lo que hoy lee `producto.stock` /
`precio_venta` / `precio_compra` directo pasa a
`producto.para_empresa(request.empresa)`): `inventory/views.py`,
`inventory/forms.py`, `sales/models.py`, `sales/views.py`,
`purchases/*` (el servicio reutilizable que ya actualiza inventario),
`reports/*`, tickets/recibos de venta y compra.

**Riesgo: medio** (mayor superficie de código, cero riesgo de pérdida
de datos por el patrón de migración en 3 pasos).

### Fase Ñ — Compras centralizadas y transferencias
Diseño completo en la sección 3. Incluye el modelo
`TransferenciaInventario` y el flujo de reparto en el mismo formulario
de confirmación de compra. **Riesgo: medio** (toca el servicio de
compras existente, pero de forma aditiva — una compra sin reparto se
comporta exactamente igual que hoy).

### Fase O — Fusión manual de duplicados
Sin cambios respecto a la v1: herramienta de revisión manual (nunca
automática), transacción atómica, reasignación de historial, sin
`DELETE` físico, con registro en auditoría. **Riesgo: medio-alto**,
única fase que toca datos históricos ya facturados — completamente
opcional, el sistema funciona sin ella.

---

## 9. Seguridad (tu punto 8, reconfirmado en cada fase)

- `request.empresa.es_principal` se valida en cada vista que permite
  compartir, editar el maestro o iniciar una transferencia — nunca
  solo se oculta el botón en el HTML.
- `empresa_activa_id` se revalida contra `empresas_accesibles` en
  **cada request** (middleware), no solo al elegirla.
- Las listas de empresas que aparecen en cualquier checkbox
  ("Empresas seleccionadas", destinos de transferencia) siempre salen
  de `empresas_accesibles` del usuario en sesión, nunca de
  `Empresa.objects.all()` sin filtrar — así no se puede forzar por
  POST directo un `empresa_id` fuera de lo permitido.
- Reportes "Todas" siempre acotados a `empresas_accesibles`.

---

## 10. Migraciones — estrategia (tu punto 9, reconfirmado)

Regla fija para las Fases L, N y Ñ:
1. Crear tablas/campos nuevos (nullable o con default seguro).
2. Backfill aditivo, con validación de conteo antes de seguir.
3. Solo después, en una migración aparte, eliminar campos antiguos que
   ya quedaron redundantes (únicamente en Fase N, paso 3 de la
   sección 8).
4. Nunca se borra ni se fusiona nada automáticamente — ni en el
   backfill ni en ninguna otra parte del plan, salvo que tú decidas
   usar la herramienta manual de la Fase O.

---

## 11. Duplicados — Fase O sigue siendo 100% manual (tu punto 10, reconfirmado)

Sin cambios: sugerencias por código/código de barras/documento/NIT
igual entre empresas distintas, nunca fusión automática, tú eliges
cuál registro queda como maestro, transacción atómica, sin `DELETE`
físico (se marca `fusionado_en`), con registro de auditoría de quién
aprobó qué.

---

## 12. Riesgos generales del plan

| Riesgo | Mitigación |
|---|---|
| Pérdida de datos en la migración de Product/Category/Client/Proveedor | Patrón de 3 pasos, validación de conteo antes de borrar columnas viejas, todas las fases probadas en `ENTREGA_FASE_N.md` antes de aplicarse a datos reales |
| Una sucursal ve o edita datos de otra por un filtro mal puesto | Todo query nuevo pasa por `empresas_accesibles`/`request.empresa`, nunca `objects.all()` sin filtrar; se agrega al checklist de cada fase un intento explícito de acceso cruzado por URL/POST |
| Reparto de compra que no cuadra (suma ≠ total comprado) | Validación server-side antes de confirmar, transacción atómica (todo o nada) |
| Categoría de un producto compartido no visible en la empresa destino | Regla de cascada automática (sección 4) o bloqueo estricto, según confirmes |
| Ambigüedad de quién administra `EmpresaAcceso` | Resuelta con el esquema de dos niveles (sección 7), pendiente tu confirmación |
| Fusión de duplicados (Fase O) reasigna mal una venta histórica | Fase completamente opcional, transacción atómica, sin `DELETE` físico, reversible |

---

## 13. Checklist de pruebas — consolidado

**Fase L**: selector de empresa aparece solo con >1 empresa accesible;
cambiar de empresa activa no requiere cerrar sesión; quitar el acceso
en caliente saca al usuario de esa empresa en el siguiente request.

**Fase M**: reporte "Todas" nunca mezcla una empresa fuera del acceso
del usuario; `?empresa=<id sin acceso>` en la URL da 403.

**Fase N**: backfill no cambia ni un solo valor de stock/precio
existente; compartir un producto no expone su categoría si esa
categoría no está también disponible (o se comparte en cascada, según
se confirme); una venta en la sucursal B solo descuenta el stock de B.

**Fase Ñ**: reparto de compra cuadra exactamente con lo comprado; no
se puede repartir hacia una empresa sin el producto habilitado;
costo_promedio de cada receptor queda correcto.

**Fase O**: fusión preserva historial de ventas/compras de ambos
registros bajo el maestro elegido; el registro descartado no se borra
físicamente y es reversible.

---

## 14. Antes de empezar la Fase L, necesito que confirmes

1. **IVA/impoconsumo** (sección 1): ¿se quedan compartidos en
   `Product` (mi asunción) o deben variar por empresa?
2. **Cascada de categoría** (sección 4): ¿se comparte automáticamente
   la categoría al compartir un producto (mi recomendación), o
   prefieres que el sistema bloquee y pida compartirla a mano primero?
3. **`EmpresaAcceso` en dos niveles** (sección 7): ¿de acuerdo con que
   el Superadministrador vincule empresas al grupo y la Empresa
   Principal decida cuáles de sus propios usuarios cambian entre
   ellas? ¿O prefieres que sea 100% el Superadministrador, usuario por
   usuario, sin intervención de la Empresa Principal?
4. **Transferencia manual fuera de una compra** (sección 3.3): ¿la
   incluimos ya en la Fase Ñ (con su propio flujo
   `pendiente→aceptar/rechazar`), o queda pendiente para más adelante
   y avanzamos primero con el reparto asociado a una compra?

Con esas 4 respuestas empiezo por la Fase L.

/*
 * Reparto de una compra a sucursales (Fase 3). Cada fila manda
 * reparto_producto[], reparto_sucursal[] y reparto_cantidad[]; el
 * servidor valida todo de nuevo (producto en la compra, sucursal propia,
 * lo repartido <= lo comprado, producto habilitado en la sucursal).
 * Las opciones de producto salen de las filas actuales del carrito.
 */
(function () {
    const cont = document.getElementById('repartoFilas');
    const datosEl = document.getElementById('datosReparto');
    const itemsBody = document.getElementById('itemsBody');
    if (!cont || !datosEl || !itemsBody) return;
    const datos = JSON.parse(datosEl.textContent);

    function productosCarrito() {
        const mapa = new Map();
        itemsBody.querySelectorAll('.item-fila').forEach(fila => {
            const id = fila.querySelector('.prod-id').value;
            if (!id) return;
            const campo = fila.querySelector('.cantidad');
            const cant = Number(campo.value) || 0;
            const previo = mapa.get(id);
            mapa.set(id, {
                nombre: fila.querySelector('.nombre-prod').textContent.trim(),
                cantidad: Math.round(((previo ? previo.cantidad : 0) + cant) * 1000) / 1000,
                paso: campo.step || '1',
            });
        });
        return mapa;
    }

    function llenarProductos(select, extra) {
        const actual = select.value || (extra && String(extra.producto_id)) || '';
        const mapa = productosCarrito();
        select.innerHTML = '<option value="">Producto…</option>';
        mapa.forEach((p, id) => {
            const op = document.createElement('option');
            op.value = id;
            op.dataset.paso = p.paso;
            op.textContent = p.nombre + ' (comprado: ' + p.cantidad + ')';
            select.appendChild(op);
        });
        if (actual && !mapa.has(actual) && extra) {
            // Carrito aún sin hidratar: conserva el producto guardado.
            const op = document.createElement('option');
            op.value = actual;
            op.dataset.paso = cantidadesInventario.paso(extra.unidad_medida);
            op.textContent = extra.producto;
            select.appendChild(op);
        }
        select.value = actual;
    }

    function agregarFila(inicial) {
        const fila = document.createElement('div');
        fila.className = 'row g-2 align-items-center reparto-fila';

        const colProd = document.createElement('div');
        colProd.className = 'col-12 col-md-5';
        const selProd = document.createElement('select');
        selProd.name = 'reparto_producto';
        selProd.className = 'form-select form-select-sm';
        colProd.appendChild(selProd);

        const colSuc = document.createElement('div');
        colSuc.className = 'col-7 col-md-3';
        const selSuc = document.createElement('select');
        selSuc.name = 'reparto_sucursal';
        selSuc.className = 'form-select form-select-sm';
        selSuc.innerHTML = '<option value="">Sucursal…</option>';
        datos.sucursales.forEach(s => {
            const op = document.createElement('option');
            op.value = s.id;
            op.textContent = s.nombre;
            selSuc.appendChild(op);
        });
        colSuc.appendChild(selSuc);

        const colCant = document.createElement('div');
        colCant.className = 'col-3 col-md-2';
        const inpCant = document.createElement('input');
        inpCant.type = 'number';
        inpCant.min = '1';
        inpCant.name = 'reparto_cantidad';
        inpCant.placeholder = 'Cant.';
        inpCant.className = 'form-control form-control-sm';
        colCant.appendChild(inpCant);

        const colQuitar = document.createElement('div');
        colQuitar.className = 'col-2 col-md-1 text-end';
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn btn-sm erp-btn-quitar';
        btn.innerHTML = '<i class="bi bi-trash"></i>';
        btn.addEventListener('click', () => fila.remove());
        colQuitar.appendChild(btn);

        fila.append(colProd, colSuc, colCant, colQuitar);
        cont.appendChild(fila);

        const ajustarPaso = () => {
            inpCant.step = selProd.selectedOptions[0]?.dataset.paso || '1';
            inpCant.min = inpCant.step;
        };
        llenarProductos(selProd, inicial);
        ajustarPaso();
        selProd.addEventListener('change', ajustarPaso);
        // Las opciones se refrescan al abrir el selector (el carrito cambia).
        ['focus', 'mousedown'].forEach(ev => selProd.addEventListener(ev, () => { llenarProductos(selProd, inicial); ajustarPaso(); }));
        if (inicial) {
            selSuc.value = String(inicial.sucursal_id);
            inpCant.value = inicial.cantidad;
        }
    }

    document.getElementById('repartoAgregar').addEventListener('click', () => agregarFila(null));
    (datos.iniciales || []).forEach(r => agregarFila(r));
})();

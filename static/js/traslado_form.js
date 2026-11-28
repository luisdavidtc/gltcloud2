/*
 * Formulario de traslado manual con varias líneas (Fase 4 de sucursales).
 * Cada línea manda linea_producto[] y linea_cantidad[]; el servidor valida
 * todo de nuevo (producto en el inventario de la empresa, stock suficiente,
 * grupo de empresas). Si el envío falla, el servidor devuelve las líneas
 * ya escritas para que no se pierdan.
 */
(function () {
    const cont = document.getElementById('trasladoLineas');
    const datosEl = document.getElementById('datosTraslado');
    if (!cont || !datosEl) return;
    const datos = JSON.parse(datosEl.textContent);

    function agregarLinea(inicial) {
        const fila = document.createElement('div');
        fila.className = 'row g-2 align-items-center';

        const colProd = document.createElement('div');
        colProd.className = 'col-12 col-md-8';
        const sel = document.createElement('select');
        sel.name = 'linea_producto';
        sel.className = 'form-select form-select-sm';
        sel.innerHTML = '<option value="">Producto…</option>';
        datos.productos.forEach(p => {
            const op = document.createElement('option');
            op.value = p.id;
            op.dataset.unidad = p.unidad_medida;
            op.textContent = p.nombre + ' (stock: ' + p.stock + ' ' + (p.unidad_medida || 'UND') + ')';
            sel.appendChild(op);
        });
        colProd.appendChild(sel);

        const colCant = document.createElement('div');
        colCant.className = 'col-8 col-md-3';
        const inp = document.createElement('input');
        inp.type = 'number';
        inp.min = '1';
        inp.name = 'linea_cantidad';
        inp.placeholder = 'Cantidad';
        inp.className = 'form-control form-control-sm';
        colCant.appendChild(inp);
        const ajusteCantidad = () => {
            const unidad = sel.selectedOptions[0]?.dataset.unidad || 'UND';
            inp.step = unidad === 'UND' ? '1' : '0.001';
            inp.min = inp.step;
        };
        sel.addEventListener('change', ajusteCantidad);

        const colQuitar = document.createElement('div');
        colQuitar.className = 'col-4 col-md-1 text-end';
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn btn-sm erp-btn-quitar';
        btn.innerHTML = '<i class="bi bi-trash"></i>';
        btn.addEventListener('click', () => fila.remove());
        colQuitar.appendChild(btn);

        fila.append(colProd, colCant, colQuitar);
        cont.appendChild(fila);
        if (inicial) {
            sel.value = String(inicial.producto_id);
            inp.value = inicial.cantidad;
        }
        ajusteCantidad();
    }

    document.getElementById('trasladoAgregar').addEventListener('click', () => agregarLinea(null));
    if ((datos.lineas || []).length) datos.lineas.forEach(l => agregarLinea(l));
    else agregarLinea(null);
})();

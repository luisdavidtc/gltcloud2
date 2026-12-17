/*
 * sale_form.js
 * Lógica del formulario dinámico de creación de ventas.
 * - Autocompletado de clientes y productos.
 * - Agregar/quitar ítems.
 * - Recalcular subtotal, descuento, IVA, total y ganancia en tiempo real.
 */
(function () {
    'use strict';

    const form = document.getElementById('ventaForm');
    if (!form) return;
    const cuentaCheckout = form.dataset.cuentaCheckout === '1';

    const clientesUrl = form.dataset.clientesUrl;
    const productosUrl = form.dataset.productosUrl;
    const productoGenericoUrl = form.dataset.imagenGenericaUrl;

    // --- Elementos del DOM ---
    const clienteBuscar = document.getElementById('clienteBuscar');
    const clienteResultados = document.getElementById('clienteResultados');
    const clienteSelect = document.getElementById('id_cliente');
    const clienteSeleccionado = document.getElementById('clienteSeleccionado');
    const editarCliente = document.getElementById('posEditarCliente');
    const clienteNombre = document.getElementById('clienteNombre');
    const clienteLimpiar = document.getElementById('clienteLimpiar');

    const productoBuscar = document.getElementById('productoBuscar');
    const productoResultados = document.getElementById('productoResultados');

    const itemsBody = document.getElementById('itemsBody');
    const filaVacia = document.getElementById('filaVacia');
    const filaTemplate = document.getElementById('filaItemTemplate');

    const descPctInput = document.getElementById('id_descuento_porcentaje');
    const claveCarrito = form.dataset.carritoMemoria;
    const productosCarrito = new Map();
    let restaurandoCarrito = true;
    let cobroEnCurso = false;

    function puedeQuitarProductos() {
        return !cobroEnCurso && !enviandoVenta && !document.getElementById('modalConfirmarVenta')?.hasAttribute('data-venta-exitosa');
    }

    const solicitarEliminacion = window.iniciarPinEliminacionPOS({
        form, puedeEliminar: puedeQuitarProductos,
        eliminar(filas) {
            for (const fila of filas) {
                productosCarrito.delete(fila);
                fila.remove();
            }
            toggleVacia();
            recalcularTotales();
        },
    });

    form.addEventListener('pos:cotizacion-guardada', () => {
        for (const fila of productosCarrito.keys()) fila.remove();
        productosCarrito.clear();
        descPctInput.value = '0';
        toggleVacia();
        recalcularTotales();
    });

    function guardarCarrito() {
        if (restaurandoCarrito || !claveCarrito) return;
        const lineas = Array.from(productosCarrito, ([fila, producto]) => ({
            producto,
            cantidad: fila.querySelector('.cantidad').value || fila.dataset.cantidadValida,
            modo: fila.querySelector('.precio-tipo').value,
            precio: fila.querySelector('.precio').value,
            descuento: fila.querySelector('.descuento').value,
        }));
        try {
            if (lineas.length) sessionStorage.setItem(claveCarrito, JSON.stringify({lineas, descuento: descPctInput.value}));
            else sessionStorage.removeItem(claveCarrito);
        } catch {
            // En navegación con almacenamiento desactivado el carrito sigue en memoria.
        }
    }

    function restaurarCarrito() {
        if (!claveCarrito) return;
        try {
            if (form.hasAttribute('data-carrito-vendido')) {
                sessionStorage.removeItem(claveCarrito);
                return;
            }
            const guardado = JSON.parse(sessionStorage.getItem(claveCarrito));
            if (!Array.isArray(guardado?.lineas)) return;
            if (descPctInput) descPctInput.value = guardado.descuento ?? '0';
            for (const linea of guardado.lineas) agregarProducto(linea.producto, linea);
        } catch {
            // El borrador puede faltar o haber sido creado con otra versión.
        }
    }


    const resSubtotal = document.getElementById('resumenSubtotal');
    const resDescuento = document.getElementById('resumenDescuento');
    const resIva = document.getElementById('resumenIva');
    const resTotal = document.getElementById('resumenTotal');
    const importeTotalBoton = document.getElementById('posTotalImporte');

    // Cliente actualmente seleccionado (para el modal de Confirmar Venta:
    // nombre a mostrar y cupo de crédito disponible). Se actualiza tanto al
    // elegir desde el buscador normal como desde el modal de Nuevo cliente.
    let clienteActual = null;
    let consultaSaldos;
    const avisosSaldos = document.querySelectorAll('[data-saldos-pos]');
    const formatoSaldos = new Intl.NumberFormat('es-CO', {style: 'currency', currency: 'COP', minimumFractionDigits: 0});

    // --- Utilidades ---
    function formatear(valor) {
        const n = Number(valor) || 0;
        return '$ ' + n.toLocaleString('es-CO', {maximumFractionDigits: 2});
    }

    function debounce(fn, ms) {
        let t;
        return function () {
            const args = arguments;
            clearTimeout(t);
            t = setTimeout(() => fn.apply(this, args), ms);
        };
    }

    // ================= Autocompletado de clientes =================
    const buscarClientes = debounce(function () {
        const q = clienteBuscar.value.trim();
        if (q.length < 1) { clienteResultados.style.display = 'none'; return; }
        fetch(clientesUrl + '?q=' + encodeURIComponent(q))
            .then(r => r.json())
            .then(data => {
                clienteResultados.innerHTML = '';
                if (!data.resultados.length) {
                    clienteResultados.innerHTML = '<span class="list-group-item text-muted">Sin resultados</span>';
                } else {
                    data.resultados.forEach(c => {
                        const item = document.createElement('button');
                        item.type = 'button';
                        item.className = 'list-group-item list-group-item-action';
                        const nombre = document.createElement('strong');
                        nombre.textContent = c.nombre;
                        const datos = document.createElement('small');
                        datos.className = 'text-muted';
                        datos.textContent = ' ' + c.documento + (c.telefono ? ' · ' + c.telefono : '');
                        item.append(nombre, datos);
                        item.addEventListener('click', () => seleccionarCliente(c));
                        clienteResultados.appendChild(item);
                    });
                }
                clienteResultados.style.display = 'block';
            });
    }, 250);

    function mostrarSaldosCliente() {
        const avisos = [];
        if (clienteActual?.saldoFavor > 0) {
            avisos.push('Saldo a favor: ' + formatoSaldos.format(clienteActual.saldoFavor));
        }
        if (clienteActual?.creditoPendiente > 0) {
            avisos.push('Saldo pendiente en ventas a crédito: ' + formatoSaldos.format(clienteActual.creditoPendiente));
        }
        for (const aviso of avisosSaldos) {
            aviso.textContent = avisos.join(' · ');
            aviso.classList.toggle('d-none', !avisos.length);
        }
    }

    async function consultarSaldosCliente(cliente) {
        consultaSaldos?.abort();
        if (cliente.documento === 'CF-000000') return;
        consultaSaldos = new AbortController();
        const {signal} = consultaSaldos;
        try {
            const url = new URL(clientesUrl, location.href);
            url.searchParams.set('saldo_cliente', cliente.id);
            const respuesta = await fetch(url, {signal, cache: 'no-store'});
            if (!respuesta.ok || respuesta.redirected) return;
            const saldos = await respuesta.json();
            if (signal.aborted || clienteActual !== cliente) return;
            cliente.saldoFavor = Number(saldos.saldo_favor) || 0;
            cliente.creditoPendiente = Number(saldos.credito_pendiente) || 0;
            mostrarSaldosCliente();
        } catch {
            // Conserva el saldo disponible en la selección si falla la consulta.
        }
    }

    function seleccionarCliente(c) {
        // Clientes creados después del GET no están en el select original.
        let option = Array.from(clienteSelect.options).find(o => o.value === String(c.id));
        if (!option) {
            option = new Option(c.nombre + ' (' + c.documento + ')', String(c.id));
            clienteSelect.add(option);
        }
        option.textContent = c.nombre + ' (' + c.documento + ')';
        clienteSelect.value = String(c.id);
        clienteNombre.textContent = c.nombre;
        if (editarCliente) editarCliente.hidden = c.documento === 'CF-000000';
        clienteSeleccionado.classList.remove('d-none');
        clienteBuscar.classList.add('d-none');
        clienteResultados.style.display = 'none';
        clienteActual = {
            id: c.id,
            nombre: c.nombre,
            documento: c.documento || '',
            cupoDisponible: parseFloat(c.cupo_disponible) || 0,
            limiteCredito: parseFloat(c.limite_credito) || 0,
            saldoFavor: parseFloat(c.saldo_favor) || 0,
        };
        mostrarSaldosCliente();
        consultarSaldosCliente(clienteActual);
        if (typeof actualizarSaldoFavorUI === 'function') actualizarSaldoFavorUI();
    }

    if (clienteBuscar) {
        clienteBuscar.addEventListener('input', buscarClientes);
    }
    if (clienteLimpiar) {
        clienteLimpiar.addEventListener('click', () => {
            clienteSelect.value = '';
            clienteSeleccionado.classList.add('d-none');
            clienteBuscar.classList.remove('d-none');
            clienteBuscar.value = '';
            clienteBuscar.focus();
            consultaSaldos?.abort();
            clienteActual = null;
            mostrarSaldosCliente();
        });
    }

    // Cliente predeterminado ("Cliente Mostrador"): si la vista lo pasó
    // (ver sales.views.sale_create, solo en un formulario nuevo por
    // GET), lo preselecciona con la misma función que usa el buscador
    // normal, para que el vendedor pueda facturar de una vez y quitarlo
    // o cambiarlo como cualquier otro cliente si lo necesita.
    if (form.dataset.clienteMostradorId) {
        seleccionarCliente({
            id: form.dataset.clienteMostradorId,
            nombre: form.dataset.clienteMostradorNombre,
            documento: form.dataset.clienteMostradorDocumento,
            cupo_disponible: form.dataset.clienteMostradorCupo,
            limite_credito: form.dataset.clienteMostradorLimite,
            saldo_favor: '0',
        });
    }

    function esCotizacion() {
        return documentoTipo?.value === 'cotizacion';
    }

    function productoAgotado(p) {
        return !esCotizacion() && p.inventariable !== false && Number(p.stock) <= 0;
    }

    const botonMostrarAgotados = document.getElementById('posMostrarAgotados');
    let mostrarAgotados = false;

    function soloProductosDisponibles() {
        return Boolean(botonMostrarAgotados) && !esCotizacion() && !mostrarAgotados;
    }

    // ================= Autocompletado de productos =================
    const buscarProductos = debounce(function () {
        const q = productoBuscar.value.trim();
        if (q.length < 1) { productoResultados.style.display = 'none'; return; }
        const params = new URLSearchParams({q});
        if (soloProductosDisponibles()) params.set('solo_disponibles', '1');
        fetch(productosUrl + '?' + params)
            .then(r => r.json())
            .then(data => {
                productoResultados.innerHTML = '';
                if (!data.resultados.length) {
                    productoResultados.innerHTML = '<span class="list-group-item text-muted">Sin resultados</span>';
                } else {
                    data.resultados.forEach(p => {
                        const item = document.createElement('button');
                        item.type = 'button';
                        item.className = 'list-group-item list-group-item-action d-flex justify-content-between';
                        const agotado = productoAgotado(p);
                        const descripcion = document.createElement('span');
                        const nombre = document.createElement('strong');
                        nombre.textContent = p.nombre;
                        const referencia = document.createElement('small');
                        referencia.className = 'text-muted';
                        referencia.textContent = ' ' + p.codigo;
                        descripcion.append(nombre, referencia);
                        const importe = document.createElement('span');
                        importe.className = (agotado ? 'text-danger' : 'text-muted') + ' small';
                        importe.textContent = 'Stock: ' + p.stock + ' ' + (p.unidad_medida || 'UND') +
                            ' · ' + formatear(p.precio_venta);
                        item.append(descripcion, importe);
                        if (agotado) {
                            item.classList.add('disabled');
                        } else {
                            item.addEventListener('click', () => agregarProducto(p));
                        }
                        productoResultados.appendChild(item);
                    });
                }
                productoResultados.style.display = 'block';
            });
    }, 250);

    if (productoBuscar) {
        productoBuscar.addEventListener('keydown', manejarEscaneo);
    }

    // ================= Lector de código de barras USB =================
    // Los lectores USB funcionan como un teclado: "escriben" el código muy
    // rápido y terminan enviando Enter. No se necesita ninguna librería:
    // basta con escuchar Enter en el mismo campo de búsqueda de productos
    // y, si el texto coincide EXACTO con el código (o código de barras) de
    // un único producto, agregarlo directo a la venta sin que el usuario
    // tenga que hacer clic en el resultado. Si no hay coincidencia exacta
    // (por ejemplo, el usuario escribió un nombre a mano y presionó Enter),
    // se deja el comportamiento normal del buscador (mostrar resultados).
    async function buscarCodigo(codigo, signal) {
        const params = new URLSearchParams({q: codigo, exacto: '1'});
        const respuesta = await fetch(productosUrl + '?' + params, {signal});
        if (!respuesta.ok) throw new Error('No se pudo consultar el catálogo.');
        return (await respuesta.json()).resultados || [];
    }

    async function agregarEscaneado(codigo, esCamara = false) {
        if (!codigo || !puedeQuitarProductos()) return;
        try {
            let productos = await buscarCodigo(codigo);
            if (!productos.length && !esCamara) {
                const respuesta = await fetch(productosUrl + '?q=' + encodeURIComponent(codigo));
                if (!respuesta.ok) throw new Error('No se pudo consultar el catálogo.');
                productos = (await respuesta.json()).resultados || [];
            }
            if (productos.length !== 1) {
                window.erpToast(productos.length ? 'Hay varios productos con ese código.' :
                    'El código no coincide con un producto de esta empresa.', 'warning');
                return;
            }
            if (productoAgotado(productos[0])) {
                window.erpToast('Este producto está agotado.', 'warning');
                return;
            }
            agregarProducto(productos[0]);
            productoBuscar.focus();
        } catch {
            window.erpToast('No se pudo consultar el código. Intenta de nuevo.', 'warning');
        }
    }

    function manejarEscaneo(evento) {
        if (evento.key !== 'Enter') return;
        evento.preventDefault();
        agregarEscaneado(productoBuscar.value.trim());
    }

    document.getElementById('posEscanearProducto')?.addEventListener('click', evento => {
        window.posAbrirCamara(evento.currentTarget, codigo => agregarEscaneado(codigo.trim(), true));
    });

    function agregarProducto(p, borrador) {
        if (!borrador && (!puedeQuitarProductos() || productoAgotado(p))) return;
        // Si ya existe la fila, solo incrementa cantidad
        const existente = cuentaCheckout ? null : itemsBody.querySelector('.item-fila .prod-id[value="' + p.id + '"]');
        if (existente) {
            const fila = existente.closest('tr');
            const cant = fila.querySelector('.cantidad');
            cantidadesInventario.mover(cant, 1);
            validarStock(fila);
            recalcularFila(fila);
            productoResultados.style.display = 'none';
            productoBuscar.value = '';
            recalcularTotales();
            return;
        }

        const clon = filaTemplate.content.cloneNode(true);
        const fila = clon.querySelector('tr');
        fila.querySelector('.nombre-prod').textContent = p.nombre;
        fila.querySelector('.codigo-prod').textContent = p.codigo + ' · ' + (p.unidad_medida || 'UND');
        fila.querySelector('.prod-id').value = p.id;
        fila.querySelector('.precio-compra').value = p.precio_compra;
        const precioInput = fila.querySelector('.precio');
        const tipoPrecio = fila.querySelector('.precio-tipo');
        const precios = {venta: p.precio_venta, ...p.precios_configurados};
        const etiquetas = {venta: 'Venta', detal: 'Detal', mayorista: 'Mayorista'};
        const modos = Object.keys(etiquetas).filter(modo => precios[modo] !== undefined);
        modos.forEach(modo => {
            const importe = formatear(precios[modo]);
            tipoPrecio.add(new Option(modos.length === 1 ? importe : etiquetas[modo] + ' · ' + importe, modo));
        });
        tipoPrecio.add(new Option(precios.personalizado === undefined
            ? 'Personalizado' : 'Personalizado · ' + formatear(precios.personalizado), 'personalizado'));
        precioInput.value = p.precio_venta;
        let personalizado = borrador?.modo === 'personalizado' ? borrador.precio : precios.personalizado ?? p.precio_venta;
        precioInput.addEventListener('input', () => { personalizado = precioInput.value; });
        tipoPrecio.addEventListener('change', () => {
            const editable = tipoPrecio.value === 'personalizado';
            precioInput.hidden = !editable;
            precioInput.readOnly = !editable;
            precioInput.required = editable;
            precioInput.value = editable ? personalizado : precios[tipoPrecio.value];
            recalcularFila(fila);
            recalcularTotales();
            if (editable) precioInput.focus();
        });
        fila.dataset.stock = p.stock;
        fila.dataset.inventariable = String(p.inventariable !== false);
        fila.dataset.precioCompra = p.precio_compra;
        // IVA incluido en el precio: % de IVA del producto (0 si es
        // Excluido/Exento), usado solo para desglosar el resumen —
        // el precio ya viene con el IVA adentro, nunca se suma aparte.
        fila.dataset.ivaPct = p.iva_porcentaje || '0';
        const img = fila.querySelector('.erp-cart-item-img');
        if (img && p.imagen) { img.src = p.imagen; }

        // Eventos de la fila
        const calcularCantidad = () => {
            validarStock(fila);
            recalcularFila(fila);
            recalcularTotales();
        };
        fila.querySelector('.precio').addEventListener('input', () => { recalcularFila(fila); recalcularTotales(); });
        fila.querySelector('.descuento').addEventListener('input', () => { recalcularFila(fila); recalcularTotales(); });
        const quitar = fila.querySelector('.quitar');
        quitar.setAttribute('aria-label', 'Quitar ' + p.nombre);
        quitar.addEventListener('click', () => solicitarEliminacion([fila], quitar));

        // Stepper +/- de cantidad: solo cambia el valor del mismo input
        // .cantidad y dispara 'input' para reutilizar el recálculo de siempre.
        const qtyInput = fila.querySelector('.cantidad');
        cantidadesInventario.configurar(qtyInput, p.unidad_medida);
        qtyInput.value = borrador?.cantidad ?? (esCotizacion() || p.inventariable === false ? 1 : Math.max(Number(qtyInput.min), Math.min(1, Number(p.stock))));
        fila.dataset.cantidadValida = qtyInput.value;
        qtyInput.required = true;
        qtyInput.addEventListener('input', calcularCantidad);
        qtyInput.addEventListener('blur', () => {
            if (!qtyInput.value) qtyInput.value = fila.dataset.cantidadValida;
            calcularCantidad();
        });
        if (borrador) {
            const modo = borrador.modo;
            if ([...tipoPrecio.options].some(opcion => opcion.value === modo)) {
                tipoPrecio.value = modo;
                const editable = modo === 'personalizado';
                precioInput.hidden = !editable;
                precioInput.readOnly = !editable;
                precioInput.required = editable;
                precioInput.value = editable ? personalizado : precios[modo];
            }
            fila.querySelector('.descuento').value = borrador.descuento ?? '0';
        }
        const qtyDec = fila.querySelector('.qty-dec');
        const qtyInc = fila.querySelector('.qty-inc');
        if (qtyDec) {
            qtyDec.addEventListener('click', () => {
                cantidadesInventario.mover(qtyInput, -1);
                qtyInput.dispatchEvent(new Event('input'));
            });
        }
        if (qtyInc) {
            qtyInc.addEventListener('click', () => {
                cantidadesInventario.mover(qtyInput, 1);
                qtyInput.dispatchEvent(new Event('input'));
            });
        }

        if (filaVacia) filaVacia.style.display = 'none';
        itemsBody.appendChild(fila);
        productosCarrito.set(fila, p);
        recalcularFila(fila);
        if (!borrador) recalcularTotales();

        productoResultados.style.display = 'none';
        productoBuscar.value = '';
    }

    function validarStock(fila) {
        const cantInput = fila.querySelector('.cantidad');
        if (!cantInput.value) return;
        if (Number(cantInput.value) < Number(cantInput.min)) {
            cantInput.value = fila.dataset.cantidadValida;
            return;
        }
        if (!esCotizacion() && fila.dataset.inventariable !== 'false') {
            const stock = Number(fila.dataset.stock) || 0;
            if (Number(cantInput.value) > stock) {
                cantInput.value = stock >= Number(cantInput.min) ? stock : fila.dataset.cantidadValida;
                cantInput.classList.add('is-invalid');
                setTimeout(() => cantInput.classList.remove('is-invalid'), 1200);
            }
        }
        fila.dataset.cantidadValida = cantInput.value;
    }

    function toggleVacia() {
        if (!itemsBody.querySelector('.item-fila') && filaVacia) {
            filaVacia.style.display = '';
        }
    }

    function recalcularFila(fila) {
        const cant = Number(fila.querySelector('.cantidad').value || fila.dataset.cantidadValida) || 0;
        const precio = parseFloat(fila.querySelector('.precio').value) || 0;
        const desc = parseFloat(fila.querySelector('.descuento').value) || 0;
        const subtotal = cantidadesInventario.importeLinea(cant, precio, desc);
        fila.querySelector('.subtotal-celda').textContent = formatear(subtotal);
        fila.dataset.subtotal = subtotal;
    }

    // ================= Totales globales =================
    // IVA incluido en el precio: el precio de cada línea YA es el precio
    // final (con IVA adentro si el producto es Gravado). El total de la
    // venta NUNCA suma el IVA de nuevo — solo se desglosa hacia adentro
    // del subtotal para mostrarlo (efectos tributarios/informativos).
    function recalcularTotales() {
        let subtotal = 0;
        let ivaElegible = 0;
        let baseElegible = 0;
        let ivaBruto = 0; // IVA contenido en el subtotal, antes del descuento global
        itemsBody.querySelectorAll('.item-fila').forEach(fila => {
            const cant = Number(fila.querySelector('.cantidad').value || fila.dataset.cantidadValida) || 0;
            const precio = parseFloat(fila.querySelector('.precio').value) || 0;
            const desc = parseFloat(fila.querySelector('.descuento').value) || 0;
            const ivaPct = parseFloat(fila.dataset.ivaPct) || 0;
            const lineaSubtotal = cantidadesInventario.importeLinea(cant, precio, desc);
            const lineaBase = ivaPct > 0 ? (lineaSubtotal / (1 + ivaPct / 100)) : lineaSubtotal;
            subtotal += lineaSubtotal;
            ivaBruto += (lineaSubtotal - lineaBase);
            if (cuponAplicado?.productos.includes(Number(fila.querySelector('.prod-id').value))) {
                baseElegible += lineaSubtotal;
                ivaElegible += lineaSubtotal - lineaBase;
            }
        });

        if (cuponAplicado && cuponAplicado.firma !== datosCupon().toString()) {
            quitarCupon(false);
            cuponMensaje.textContent = 'El carrito o cliente cambió. Aplica el cupón otra vez.';
        }
        const descPct = parseFloat(descPctInput.value) || 0;
        // Los importes llegan en centavos. Redondeo a par, como Decimal en Django.
        const numerador = Math.round(subtotal * 100) * Math.round(descPct * 100);
        const resto = numerador % 10000;
        const base = Math.floor(numerador / 10000);
        const descValor = cuponAplicado?.descuento ?? (base + Number(resto > 5000 || (resto === 5000 && base % 2 === 1))) / 100;
        const total = Math.max(Math.round((subtotal - descValor) * 100) / 100, 0);
        const factorDescuento = subtotal > 0 ? (total / subtotal) : 1;
        const ivaNeto = cuponAplicado && baseElegible
            ? ivaBruto - ivaElegible * descValor / baseElegible
            : ivaBruto * factorDescuento;
        const ivaValor = Math.round(ivaNeto * 100) / 100;

        const subtotalSinIva = Math.round((subtotal - ivaBruto) * 100) / 100;
        const baseNeta = Math.round((total - ivaValor) * 100) / 100;
        const descuentoSinIva = Math.max(Math.round((subtotalSinIva - baseNeta) * 100) / 100, 0);
        resSubtotal.textContent = formatear(subtotalSinIva);
        resDescuento.textContent = '- ' + formatear(descuentoSinIva);
        resIva.textContent = formatear(ivaValor);
        resTotal.textContent = formatear(total);
        if (importeTotalBoton) importeTotalBoton.textContent = resTotal.textContent;

        guardarCarrito();
        return { subtotal, descValor, ivaValor, total, baseElegible };
    }

    if (descPctInput) descPctInput.addEventListener('input', recalcularTotales);

    const cuponEntrada = document.getElementById('posCuponEntrada');
    const cuponCodigo = document.getElementById('posCuponCodigo');
    const cuponMensaje = document.getElementById('posCuponMensaje');
    const cuponAplicar = document.getElementById('posCuponAplicar');
    const cuponQuitar = document.getElementById('posCuponQuitar');
    const documentoTipo = document.getElementById('posDocumentoTipo');
    const cuponQR = document.getElementById('posCuponQR');
    const cuponImagen = document.getElementById('posCuponImagen');
    let descuentoPrevio = null;
    let intentoCupon = 0;
    let cuponAplicado = null;

    function datosCupon() {
        const valores = new URLSearchParams();
        valores.set('cupon_codigo', cuponEntrada.value.trim());
        valores.set('cliente', clienteSelect.value);
        for (const campo of itemsBody.querySelectorAll('.prod-id, .cantidad, .precio, .descuento')) {
            valores.append(campo.name, campo.value || (campo.matches('.cantidad') ? campo.closest('.item-fila').dataset.cantidadValida : '') || '0');
        }
        return valores;
    }

    function quitarCupon(recalcular = true) {
        cuponAplicado = null;
        intentoCupon++;
        cuponCodigo.value = '';
        cuponMensaje.textContent = '';
        cuponQuitar.hidden = true;
        cuponAplicar.disabled = false;
        if (descuentoPrevio !== null) {
            descPctInput.value = descuentoPrevio;
            descPctInput.readOnly = false;
            descuentoPrevio = null;
            if (recalcular) recalcularTotales();
        }
    }

    async function aplicarCupon() {
        const codigo = cuponEntrada.value.trim();
        if (!codigo || (documentoTipo && documentoTipo.value !== 'pos')) return;
        quitarCupon();
        const intento = intentoCupon;
        cuponAplicar.disabled = true;
        try {
            const csrf = form.querySelector('[name=csrfmiddlewaretoken]').value;
            const parametros = datosCupon();
            const respuesta = await fetch(form.dataset.cuponUrl, {
                method: 'POST',
                headers: {'X-CSRFToken': csrf},
                body: parametros,
            });
            const datos = await respuesta.json();
            if (intento !== intentoCupon || parametros.toString() !== datosCupon().toString()) return;
            if (!respuesta.ok) throw new Error(datos.error || 'No se pudo validar el cupón.');
            descuentoPrevio = descPctInput.value;
            descPctInput.value = '0';
            descPctInput.readOnly = true;
            cuponCodigo.value = datos.codigo;
            cuponEntrada.value = datos.codigo;
            cuponAplicado = {descuento: Number(datos.descuento), productos: datos.productos, firma: datosCupon().toString()};
            cuponMensaje.textContent = datos.codigo + ' · ' + formatear(cuponAplicado.descuento) + ' de descuento';
            cuponQuitar.hidden = false;
            recalcularTotales();
        } catch (error) {
            if (intento === intentoCupon) cuponMensaje.textContent = error.message || 'No se pudo validar el cupón.';
        } finally {
            if (intento === intentoCupon) cuponAplicar.disabled = false;
        }
    }

    if (cuponEntrada) {
        cuponAplicar.addEventListener('click', aplicarCupon);
        cuponQuitar.addEventListener('click', () => { quitarCupon(); cuponEntrada.value = ''; });
        cuponEntrada.addEventListener('input', quitarCupon);
        cuponEntrada.addEventListener('keydown', evento => {
            if (evento.key === 'Enter') { evento.preventDefault(); aplicarCupon(); }
        });
        if (documentoTipo) {
            new MutationObserver(() => {
                if (documentoTipo.value !== 'pos') quitarCupon();
            }).observe(documentoTipo, {attributes: true, attributeFilter: ['disabled']});
        }
        if (window.BarcodeDetector) {
            window.BarcodeDetector.getSupportedFormats().then(formatos => {
                cuponQR.hidden = !formatos.includes('qr_code');
            }).catch(() => {});
            cuponQR.addEventListener('click', () => cuponImagen.click());
            cuponImagen.addEventListener('change', async () => {
                const archivo = cuponImagen.files[0];
                cuponImagen.value = '';
                if (!archivo) return;
                try {
                    const lector = new window.BarcodeDetector({formats: ['qr_code']});
                    const codigos = await lector.detect(archivo);
                    if (codigos.length !== 1) throw new Error('QR no identificado');
                    cuponEntrada.value = codigos[0].rawValue;
                    aplicarCupon();
                } catch {
                    cuponMensaje.textContent = 'No se pudo leer el QR. Escribe el código o usa el lector de caja.';
                }
            });
        }
    }

    // Cerrar dropdowns al hacer clic fuera
    document.addEventListener('click', function (e) {
        if (clienteResultados && !clienteResultados.contains(e.target) && e.target !== clienteBuscar) {
            clienteResultados.style.display = 'none';
        }
        if (productoResultados && !productoResultados.contains(e.target) && e.target !== productoBuscar) {
            productoResultados.style.display = 'none';
        }
    });

    const responsable = form.elements.namedItem('responsable');
    const claveResponsable = form.dataset.responsableMemoria;
    if (responsable && claveResponsable) {
        if (form.hasAttribute('data-restaurar-responsable')) {
            try {
                const recordado = localStorage.getItem(claveResponsable);
                if (recordado !== null && [...responsable.options].some(opcion => opcion.value === recordado)) {
                    responsable.value = recordado;
                }
            } catch {
                // El POS sigue disponible cuando el navegador bloquea el almacenamiento.
            }
        }
        responsable.addEventListener('change', () => {
            try {
                localStorage.setItem(claveResponsable, responsable.value);
            } catch {
                // La selección actual se puede usar aunque no se pueda recordar.
            }
        });
    }

    let enviandoVenta = false;
    window.addEventListener('beforeunload', evento => {
        if (enviandoVenta || !itemsBody.querySelector('.item-fila')) return;
        evento.preventDefault();
        evento.returnValue = '';
    });
    window.addEventListener('pageshow', () => { enviandoVenta = false; });

    function mostrarBloqueoPorCosto({subtotal, total, descValor, baseElegible}) {
        const factor = subtotal > 0 ? total / subtotal : 0;
        const productos = [...itemsBody.querySelectorAll('.item-fila')].filter(fila => {
            const costo = Number(fila.dataset.precioCompra);
            const unidades = Number(fila.querySelector('.cantidad').value);
            const precio = Number(fila.querySelector('.precio').value);
            const descuento = Number(fila.querySelector('.descuento').value);
            const aplica = cuponAplicado?.productos.includes(Number(fila.querySelector('.prod-id').value));
            const factorItem = cuponAplicado ? (aplica && baseElegible ? 1 - descValor / baseElegible : 1) : factor;
            const ventaNeta = Math.max(precio * unidades - descuento, 0) * factorItem;
            return costo > 0 && unidades > 0 && Math.round(ventaNeta * 100) < Math.round(costo * unidades * 100);
        }).map(fila => fila.querySelector('.nombre-prod').textContent.trim());
        const bloqueada = productos.length > 0;
        const aviso = document.getElementById('avisoVentaBajoCosto');
        aviso.hidden = !bloqueada;
        aviso.querySelector('#detalleVentaBajoCosto').textContent = bloqueada
            ? 'Ajusta el precio o los descuentos antes de facturar. Productos por debajo del costo: '
                + [...new Set(productos)].join(', ') + '.'
            : '';
        btnFinalizarVenta.disabled = bloqueada;
        return bloqueada;
    }

    // ================= Validación al enviar =================
    form.addEventListener('submit', function (e) {
        if (!clienteSelect.value) {
            e.preventDefault();
            window.erpToast('Debes seleccionar un cliente.', 'warning');
            return;
        }
        if (!itemsBody.querySelector('.item-fila')) {
            e.preventDefault();
            window.erpToast('Debes agregar al menos un producto.', 'warning');
            return;
        }
        if (e.defaultPrevented) return;
        if (mostrarBloqueoPorCosto(recalcularTotales())) {
            e.preventDefault();
            return;
        }
        enviandoVenta = true;
    });

    const btnGuardar = document.getElementById('btnGuardar');
    document.getElementById('posTotalBoton')?.addEventListener('click', () => {
        if (!documentoTipo || documentoTipo.value === 'pos') btnGuardar?.click();
    });

    function validarAntesDeConfirmar() {
        if (cuponAplicado) recalcularTotales();
        if ([...itemsBody.querySelectorAll('.item-fila')].some(fila =>
            fila.dataset.inventariable !== 'false' &&
            Number(fila.querySelector('.cantidad').value) > Number(fila.dataset.stock))) {
            window.erpToast('Revisa las cantidades: hay productos sin stock suficiente para vender.', 'warning');
            return false;
        }
        if (cuponEntrada?.value.trim() && !cuponCodigo.value && (!documentoTipo || documentoTipo.value === 'pos')) {
            cuponMensaje.textContent = 'Aplica el cupón o borra el código antes de cobrar.';
            cuponEntrada.focus();
            return false;
        }
        if (!clienteSelect.value) {
            window.erpToast('Debes seleccionar un cliente.', 'warning');
            return false;
        }
        if (!itemsBody.querySelector('.item-fila')) {
            window.erpToast('Debes agregar al menos un producto.', 'warning');
            return false;
        }
        return true;
    }

    // ================= Modal: Nuevo cliente =================
    const modalClienteEl = document.getElementById('modalNuevoCliente');
    const modalCliente = modalClienteEl ? bootstrap.Modal.getOrCreateInstance(modalClienteEl) : null;
    const modalClienteBuscar = document.getElementById('modalClienteBuscar');
    const modalClienteTabla = document.getElementById('modalClienteTabla');
    const formNuevoCliente = document.getElementById('formNuevoCliente');
    const modalClienteErrores = document.getElementById('modalClienteErrores');
    const modalClienteAccion = document.getElementById('posClienteAccion');
    const panelBusquedaCliente = document.getElementById('posBuscarClientesModal');
    let urlClienteEditado = '';

    editarCliente?.addEventListener('click', async () => {
        if (!clienteActual || editarCliente.disabled) return;
        const id = clienteActual.id;
        const url = editarCliente.dataset.url.replace('/0/', '/' + id + '/');
        editarCliente.disabled = true;
        try {
            const respuesta = await fetch(url);
            if (!respuesta.ok) throw new Error();
            const {campos} = await respuesta.json();
            if (String(clienteActual?.id) !== String(id)) return;
            formNuevoCliente.reset();
            for (const control of formNuevoCliente.elements) {
                if (!Object.hasOwn(campos, control.name)) continue;
                if (control.type === 'radio') control.checked = control.value === campos[control.name];
                else control.value = campos[control.name] || '';
            }
            formNuevoCliente.querySelector('[name="tipo_persona"]:checked')?.dispatchEvent(new Event('change'));
            urlClienteEditado = url;
            panelBusquedaCliente.hidden = true;
            modalClienteAccion.textContent = 'Editar cliente';
            modalCliente.show(editarCliente);
        } catch {
            window.erpToast('Este cliente no se puede editar desde la empresa activa.', 'warning');
        } finally {
            editarCliente.disabled = false;
        }
    });
    const clientesModalUrl = form.dataset.clientesModalUrl;

    function renderFilaVaciaModal(mensaje) {
        modalClienteTabla.innerHTML = '<tr><td colspan="6" class="text-center text-muted py-3">' + mensaje + '</td></tr>';
    }

    let modalBusquedaSeq = 0, modalBusquedaController = null, clienteCreando = false;
    const buscarClientesModal = debounce(function () {
        if (!modalClienteEl.classList.contains('show')) return;
        const seq = ++modalBusquedaSeq;
        if (modalBusquedaController) modalBusquedaController.abort();
        modalBusquedaController = new AbortController();
        const q = modalClienteBuscar.value.trim();
        if (!clientesModalUrl) return;
        fetch(clientesModalUrl + '?q=' + encodeURIComponent(q), {signal:modalBusquedaController.signal})
            .then(r => { if (!r.ok) throw new Error('No se pudo buscar clientes.'); return r.json(); })
            .then(data => {
                if (seq !== modalBusquedaSeq || !modalClienteEl.classList.contains('show')) return;
                const resultados = data.resultados || [];
                if (!resultados.length) {
                    renderFilaVaciaModal('Sin clientes para mostrar.');
                    return;
                }
                modalClienteTabla.innerHTML = '';
                resultados.forEach(c => {
                    const fila = document.createElement('tr');
                    [c.documento,c.nombre,c.tipo_persona,c.telefono || '—',c.ciudad || '—'].forEach(value => {
                        const td = document.createElement('td'); td.textContent = value || ''; fila.append(td);
                    });
                    const action = document.createElement('td');
                    const button = document.createElement('button');button.type='button';button.className='btn-seleccionar-cliente';button.textContent='Seleccionar';
                    action.append(button);fila.append(action);
                    fila.querySelector('.btn-seleccionar-cliente').addEventListener('click', () => {
                        seleccionarCliente(c);
                        modalCliente && modalCliente.hide();
                    });
                    modalClienteTabla.appendChild(fila);
                });
            }).catch(error => {
                if (error.name !== 'AbortError' && seq === modalBusquedaSeq && modalClienteEl.classList.contains('show')) renderFilaVaciaModal('No se pudo buscar clientes. Reintenta.');
            });
    }, 250);

    if (modalClienteBuscar) {
        modalClienteBuscar.addEventListener('input', buscarClientesModal);
    }
    if (modalClienteEl) {
        modalClienteEl.addEventListener('shown.bs.modal', () => {
            modalClienteErrores.textContent = '';
            if (clienteResultados) clienteResultados.style.display = 'none';
            modalClienteBuscar.value = '';
            renderFilaVaciaModal('Escribe para buscar…');
            if (urlClienteEditado) formNuevoCliente.elements.nombre.focus();
            else modalClienteBuscar.focus();
            actualizarDigitoVerificacionModal();
        });
    }

    if (modalClienteEl) {
        modalClienteEl.addEventListener('hide.bs.modal', e => { if (clienteCreando) e.preventDefault(); });
        modalClienteEl.addEventListener('hidden.bs.modal', () => {
            ++modalBusquedaSeq;
            if (modalBusquedaController) modalBusquedaController.abort();
            urlClienteEditado = '';
            panelBusquedaCliente.hidden = false;
            modalClienteAccion.textContent = 'Crear cliente nuevo';
            formNuevoCliente.reset(); modalClienteErrores.textContent = '';
            modalClienteBuscar.value = ''; renderFilaVaciaModal('Escribe para buscar…');
            modalApellidoWrap.classList.remove('d-none');
            modalNombreLabel.textContent = 'Nombre *';
            actualizarDigitoVerificacionModal();
            // No limpiar clienteActual/id_cliente: es independiente del tipo de documento.
        });
    }

    // Persona Natural / Jurídica: ajusta el formulario en vivo (razón
    // social va en "Nombre"; el apellido solo aplica a Persona Natural).
    const modalNombreLabel = document.getElementById('modalNombreLabel');
    const modalApellidoWrap = document.getElementById('modalApellidoWrap');
    document.querySelectorAll('input[name="tipo_persona"]').forEach(radio => {
        radio.addEventListener('change', () => {
            const esJuridica = radio.value === 'juridica' && radio.checked;
            if (radio.checked) {
                modalNombreLabel.innerHTML = esJuridica
                    ? 'Razón Social <span class="text-danger">*</span>'
                    : 'Nombre <span class="text-danger">*</span>';
                modalApellidoWrap.classList.toggle('d-none', esJuridica);
            }
            actualizarDigitoVerificacionModal();
        });
    });

    // Documento + DV: el dígito de verificación solo aplica a Persona
    // Jurídica con tipo de identificación NIT (se oculta y se limpia en
    // cualquier otro caso). Lógica compartida en clients_modal.js.
    const modalWrapDV = document.getElementById('modalWrapDigitoVerificacion');
    const modalInputDV = document.getElementById('modalDigitoVerificacion');
    const modalSelectTipoIdentificacion = formNuevoCliente
        ? formNuevoCliente.querySelector('select[name="tipo_identificacion"]')
        : null;

    const actualizarDigitoVerificacionModal = window.ClientesModal
        ? window.ClientesModal.wireDigitoVerificacion({
            form: formNuevoCliente,
            wrapEl: modalWrapDV,
            inputEl: modalInputDV,
            tipoIdentificacionSelect: modalSelectTipoIdentificacion,
        })
        : function () {};

    if (formNuevoCliente) {
        formNuevoCliente.addEventListener('submit', function (e) {
            e.preventDefault();
            if (clienteCreando || !formNuevoCliente.reportValidity()) return;
            clienteCreando = true;
            const submit = formNuevoCliente.querySelector('[type=submit]');
            if (submit) submit.disabled = true;
            const liberar = () => { clienteCreando = false; if (submit) submit.disabled = false; };
            modalClienteErrores.innerHTML = '';
            window.ClientesModal.enviarClienteAjax({
                form: formNuevoCliente,
                url: urlClienteEditado || formNuevoCliente.dataset.crearUrl,
                onSuccess: function (cliente) {
                    const editado = Boolean(urlClienteEditado);
                    liberar();
                    seleccionarCliente(cliente);
                    formNuevoCliente.reset();
                    actualizarDigitoVerificacionModal();
                    modalCliente && modalCliente.hide();
                    if (window.erpToast) window.erpToast(editado ? 'Cliente actualizado correctamente.' : 'Cliente creado correctamente.', 'success');
                },
                onError: function (errores) {
                    liberar();
                    const mensajes = [];
                    Object.values(errores).forEach(lista => lista.forEach(m => mensajes.push(m)));
                    modalClienteErrores.textContent = mensajes.length ? mensajes.join(' ') : 'No se pudo crear el cliente. Revisa los datos.';
                },
                onNetworkError: function () {
                    liberar();
                    modalClienteErrores.innerHTML = '<div>No se pudo conectar con el servidor. Intenta de nuevo.</div>';
                },
            });
        });
    }

    // ================= Modal: Confirmar Venta (pagos mixtos) =================
    // Una venta se puede pagar con 1 a 3 métodos combinados (ver
    // sales.models.SalePayment). `lineasPago` guarda el estado en memoria
    // de las líneas agregadas en el modal; se envían al servidor como
    // inputs ocultos pago_metodo[]/pago_valor[] (ver #pagosHiddenInputs
    // en sale_form.html) justo antes de enviar el formulario.
    const modalConfirmarEl = document.getElementById('modalConfirmarVenta');
    const modalConfirmar = modalConfirmarEl ? new bootstrap.Modal(modalConfirmarEl) : null;
    const confTotal = document.getElementById('confTotal');
    const confCantidad = document.getElementById('confCantidad');
    const confCliente = document.getElementById('confCliente');
    const confObservaciones = document.getElementById('confObservaciones');
    const metodoPagoSelector = document.getElementById('metodoPagoSelector');
    const lineasPagoContenedor = document.getElementById('lineasPago');
    const pagoFaltante = document.getElementById('pagoFaltante');
    const avisoSinMetodo = document.getElementById('avisoSinMetodo');
    const avisoPagoIncompleto = document.getElementById('avisoPagoIncompleto');
    const pagosHiddenInputs = document.getElementById('pagosHiddenInputs');
    const btnFinalizarVenta = document.getElementById('btnFinalizarVenta');
    const observacionesInput = document.getElementById('id_observaciones');

    const MAXIMO_LINEAS_PAGO = 3;

    // ---------- Venta a crédito ----------
    // Con el interruptor activo, las líneas de pago son el ABONO INICIAL
    // (opcional, puede ser 0 líneas) y lo que falte hasta el total queda
    // como cuenta por cobrar. Se envía como `venta_credito=1` y
    // `fecha_vencimiento` (inputs ocultos, ver finalizarVenta); el servidor
    // lo revalida todo (sales.views.sale_create -> creditos.services).
    const creditoSwitch = document.getElementById('ventaCreditoSwitch');
    const creditoBox = document.getElementById('creditoBox');
    const creditoPanel = document.getElementById('creditoPanel');
    const creditoClienteNombre = document.getElementById('creditoClienteNombre');
    const creditoAvisoCliente = document.getElementById('creditoAvisoCliente');
    const creditoCupo = document.getElementById('creditoCupo');
    const creditoCupoValor = document.getElementById('creditoCupoValor');
    const creditoAbono = document.getElementById('creditoAbono');
    const creditoSaldo = document.getElementById('creditoSaldo');
    const creditoVence = document.getElementById('creditoVence');
    const btnCreditoCliente = document.getElementById('btnCreditoCliente');
    // Financiación en cuotas (opcional): se envía como numero_cuotas,
    // periodicidad, fecha_primera_cuota, tasa_interes, tasa_mora y
    // dias_gracia; el servidor arma el plan (creditos.services.configurar_plan).
    const cuotasCampos = {
        numero_cuotas: document.getElementById('creditoCuotas'),
        periodicidad: document.getElementById('creditoPeriodicidad'),
        fecha_primera_cuota: document.getElementById('creditoPrimera'),
        tasa_interes: document.getElementById('creditoInteres'),
        tasa_mora: document.getElementById('creditoMoraTasa'),
        dias_gracia: document.getElementById('creditoGracia'),
    };
    function camposCuotasCredito() {
        const n = cuotasCampos.numero_cuotas ? parseInt(cuotasCampos.numero_cuotas.value, 10) : 0;
        if (!(n > 0)) return '';
        return Object.keys(cuotasCampos).map(nombre => {
            const el = cuotasCampos[nombre];
            return el && el.value !== '' ? '<input type="hidden" name="' + nombre + '" value="' + el.value + '">' : '';
        }).join('');
    }
    function limpiarCuotasCredito() {
        if (cuotasCampos.numero_cuotas) cuotasCampos.numero_cuotas.value = '';
        if (cuotasCampos.fecha_primera_cuota) cuotasCampos.fecha_primera_cuota.value = '';
        if (cuotasCampos.tasa_interes) cuotasCampos.tasa_interes.value = '0';
        if (cuotasCampos.tasa_mora) cuotasCampos.tasa_mora.value = '0';
        if (cuotasCampos.dias_gracia) cuotasCampos.dias_gracia.value = '0';
    }
    const pagoEtiquetaMetodos = document.getElementById('pagoEtiquetaMetodos');
    const pagoAyudaMetodos = document.getElementById('pagoAyudaMetodos');
    const resumenFaltanteLabel = document.getElementById('resumenFaltanteLabel');
    const CODIGOS_FINANCIADOS = ['credito', 'plan_separe'];
    let restaurarPagoAlReabrir = false;

    function creditoActivo() {
        return !!(creditoSwitch && creditoSwitch.checked);
    }

    function esClienteMostrador(c) {
        if (!c) return true;
        return String(c.id) === String(form.dataset.clienteMostradorId || '') || c.documento === 'CF-000000';
    }

    function refrescarPanelCredito() {
        if (!creditoSwitch) return;
        const on = creditoActivo();
        creditoPanel.classList.toggle('d-none', !on);
        creditoBox.classList.toggle('is-on', on);
        if (pagoEtiquetaMetodos) pagoEtiquetaMetodos.textContent = on ? 'Abono inicial (opcional)' : 'Método de pago';
        if (pagoAyudaMetodos) pagoAyudaMetodos.textContent = on ? 'Sin abono, el total queda a crédito' : 'Selecciona uno o combina hasta 3';
        if (resumenFaltanteLabel) resumenFaltanteLabel.textContent = on ? 'Saldo a crédito' : 'Faltante';
        if (!on) return;
        const mostrador = esClienteMostrador(clienteActual);
        creditoClienteNombre.textContent = mostrador && clienteActual ? clienteActual.nombre + ' — selecciona un cliente real'
            : (clienteActual ? clienteActual.nombre : '—');
        creditoAvisoCliente.classList.toggle('d-none', !mostrador);
        const limite = clienteActual ? clienteActual.limiteCredito : 0;
        creditoCupo.classList.toggle('d-none', !(limite > 0) || mostrador);
        if (limite > 0 && clienteActual) creditoCupoValor.textContent = formatear(clienteActual.cupoDisponible);
        const abono = totalAsignado();
        const saldo = Math.round((totalesActuales.total - abono) * 100) / 100;
        creditoAbono.textContent = formatear(abono);
        creditoSaldo.textContent = formatear(Math.max(saldo, 0));
        creditoSaldo.classList.toggle('text-danger', saldo > 0);
        creditoSaldo.classList.toggle('text-success', saldo <= 0);
    }

    function abrirSelectorClienteDesdePago() {
        // Los dos modales no pueden estar abiertos a la vez: se cierra el de
        // pago, se abre el de clientes (buscar o registrar) y al cerrarlo se
        // vuelve al de pago conservando lo ya digitado (restaurarPagoAlReabrir).
        if (!modalCliente || !modalConfirmar) return;
        restaurarPagoAlReabrir = true;
        modalConfirmarEl.addEventListener('hidden.bs.modal', () => modalCliente.show(), { once: true });
        modalConfirmar.hide();
    }

    let totalesActuales = { total: 0 };
    // Cada línea: { id, nombre, icono, codigo, valor, recibido } — `id`
    // es el pk del `company.PaymentMethod` elegido (métodos
    // configurables desde Configuración → Métodos de pago; ver
    // sales.views._crear_pagos_de_venta, que valida ese pk en el
    // servidor). `codigo` identifica los dos comportamientos especiales
    // que reconoce el backend por código, no por nombre: 'efectivo'
    // (recibido/cambio) y 'credito' (cupo del cliente). `recibido` solo
    // aplica a la línea en efectivo (si existe), para calcular su cambio.
    let lineasPago = [];
    let metodoPagoDictado = '';

    function totalAsignado() {
        return lineasPago.reduce((acc, l) => acc + (parseFloat(l.valor) || 0), 0);
    }

    // Redondeado a centavos para no arrastrar residuos de coma flotante
    // (ej. 0.1 + 0.2) al comparar contra el total.
    function restantePorCubrir() {
        return Math.round((totalesActuales.total - totalAsignado()) * 100) / 100;
    }

    function actualizarLineaEfectivo(idx) {
        const linea = lineasPago[idx];
        const cambio = Math.max((parseFloat(linea.recibido) || 0) - (parseFloat(linea.valor) || 0), 0);
        const insuficiente = (parseFloat(linea.recibido) || 0) < (parseFloat(linea.valor) || 0);
        const cambioEl = document.getElementById('pagoCambio' + idx);
        const avisoEl = document.getElementById('pagoAvisoRecibido' + idx);
        if (cambioEl) cambioEl.textContent = formatear(cambio);
        if (avisoEl) avisoEl.classList.toggle('d-none', !insuficiente);

        // Espejo en el resumen final (solo puede haber una línea en
        // efectivo a la vez, ver metodoPagoSelector: un método ya agregado
        // se deshabilita), no cambia el cálculo, solo lo refleja arriba.
        const resumenCambioWrap = document.getElementById('resumenCambioWrap');
        const resumenCambio = document.getElementById('resumenCambio');
        if (resumenCambioWrap && resumenCambio) {
            resumenCambioWrap.classList.toggle('d-none', cambio <= 0);
            resumenCambio.textContent = formatear(cambio);
        }
    }

    function actualizarLineaCredito(idx) {
        const linea = lineasPago[idx];
        const cupo = clienteActual ? clienteActual.cupoDisponible : 0;
        const avisoEl = document.getElementById('pagoAvisoCupo' + idx);
        if (avisoEl) avisoEl.classList.toggle('d-none', cupo >= (parseFloat(linea.valor) || 0));
    }

    function actualizarFaltante() {
        const restante = restantePorCubrir();
        const enCredito = creditoActivo();
        pagoFaltante.textContent = (restante < 0 ? '- ' : '') + formatear(Math.abs(restante));
        // En venta a crédito el "faltante" es el saldo que queda por cobrar:
        // es lo esperado, no un error de la suma.
        pagoFaltante.classList.toggle('text-danger', enCredito ? restante <= 0 : restante !== 0);
        pagoFaltante.classList.toggle('text-success', !enCredito && restante === 0 && lineasPago.length > 0);
        if (restante === 0 || enCredito) avisoPagoIncompleto.classList.add('d-none');

        // Espejo visual del resumen (Total / Entregado / Faltante), y
        // de la etiqueta "Forma de pago" (Contado / Crédito / Mixto,
        // según los métodos ya agregados). Puramente informativo: no
        // agrega ningún control nuevo ni cambia lineasPago.
        const faltanteWrap = pagoFaltante.closest('.erp-pago-resumen-item');
        if (faltanteWrap) faltanteWrap.classList.toggle('erp-pago-resumen-item--ok', enCredito ? restante > 0 : (restante === 0 && lineasPago.length > 0));
        const resumenEntregado = document.getElementById('resumenEntregado');
        if (resumenEntregado) resumenEntregado.textContent = formatear(totalAsignado());
        const confFormaPago = document.getElementById('confFormaPago');
        if (confFormaPago) {
            if (enCredito) {
                confFormaPago.textContent = 'Crédito';
            } else if (lineasPago.length === 0) {
                confFormaPago.textContent = 'Contado';
            } else if (lineasPago.length === 1) {
                confFormaPago.textContent = lineasPago[0].codigo === 'credito' ? 'Crédito' : 'Contado';
            } else {
                confFormaPago.textContent = 'Mixto';
            }
        }

        // Permite añadir otro método y repartir el total aunque el primero lo cubra.
        const opciones = [...metodoPagoSelector.options].filter(opcion => opcion.value);
        opciones.forEach(opcion => {
            const yaAgregado = lineasPago.some(linea => linea.id === opcion.value);
            opcion.hidden = enCredito && CODIGOS_FINANCIADOS.includes(opcion.dataset.metodoCodigo);
            opcion.disabled = opcion.hidden || yaAgregado || lineasPago.length >= MAXIMO_LINEAS_PAGO;
        });
        metodoPagoSelector.disabled = opciones.every(opcion => opcion.disabled);
        refrescarPanelCredito();
    }

    function leerMontoPago(input) {
        const original = input.value;
        const inicio = input.selectionStart;
        const relevantes = texto => texto.replace(/[^0-9,]/g, '');
        const despues = relevantes(original.slice(inicio)).length;
        const [entero, ...fracciones] = relevantes(original).split(',');
        const unidades = (entero.replace(/^0+(?=[0-9])/, '') || '0').slice(0, 12);
        const centavos = fracciones.join('').slice(0, 2);
        const valor = Number(unidades + '.' + centavos);
        const importe = '$ ' + unidades.replace(/\B(?=(\d{3})+(?!\d))/g, '.') +
            (fracciones.length ? ',' + centavos : '');
        if (original !== importe) {
            input.value = importe;
            let posicion = importe.length;
            let pendientes = despues;
            while (posicion > 2 && pendientes > 0) {
                posicion--;
                if (/[0-9,]/.test(importe[posicion])) pendientes--;
            }
            input.setSelectionRange(posicion, posicion);
        }
        return valor;
    }

    function renderLineasPago() {
        lineasPagoContenedor.innerHTML = lineasPago.map((linea, idx) => {
            let extra = '';
            if (linea.codigo === 'efectivo') {
                extra = `
                    <div class="mt-2">
                        <label class="form-label small mb-1">Monto entregado</label>
                        <input type="text" inputmode="decimal" class="form-control form-control-sm linea-recibido" data-idx="${idx}" value="${formatear(linea.recibido)}" aria-label="Monto entregado">
                        <div class="d-flex justify-content-between small mt-2">
                            <span>Cambio</span><span class="fw-semibold" id="pagoCambio${idx}">${formatear(0)}</span>
                        </div>
                        <div class="text-danger small mt-1 d-none" id="pagoAvisoRecibido${idx}">El valor recibido es menor a esta línea.</div>
                    </div>`;
            } else if (linea.codigo === 'credito') {
                const cupo = clienteActual ? clienteActual.cupoDisponible : 0;
                extra = `
                    <div class="small text-muted mt-2">Cupo disponible: <strong>${formatear(cupo)}</strong></div>
                    <div class="text-danger small mt-1 d-none" id="pagoAvisoCupo${idx}">Cupo insuficiente para esta línea.</div>`;
            }
            if (linea.convenio) {
                extra += Object.entries(linea.campos).map(([campo, obligatorio]) => `
                    <label class="form-label small mt-2 mb-0">
                        ${{autorizacion: 'Autorización', voucher: 'Número de voucher', beneficiario: 'Documento del beneficiario'}[campo]}
                        <input type="text" class="form-control form-control-sm linea-convenio" data-idx="${idx}"
                            data-campo="${campo}" maxlength="${campo === 'beneficiario' ? 30 : 80}"
                            ${obligatorio ? 'required' : ''}>
                    </label>`).join('');
            }
            return `
                <div class="erp-linea-pago">
                    <div class="erp-linea-pago-header">
                        <span class="linea-metodo-nombre"></span>
                        <button type="button" class="erp-linea-pago-quitar" data-idx="${idx}" aria-label="Quitar este método">✕ Quitar</button>
                    </div>
                    <input type="text" inputmode="decimal" class="form-control form-control-sm linea-valor" data-idx="${idx}" value="${formatear(linea.valor)}" aria-label="Valor del método de pago">
                    ${extra}
                </div>`;
        }).join('');

        lineasPagoContenedor.querySelectorAll('.linea-convenio').forEach(input => {
            const linea = lineasPago[Number(input.dataset.idx)];
            const campo = input.dataset.campo;
            input.value = linea.referencias[campo] || '';
            input.addEventListener('input', () => { linea.referencias[campo] = input.value.trim(); });
        });
        lineasPagoContenedor.querySelectorAll('.linea-metodo-nombre').forEach((etiqueta, idx) => {
            etiqueta.textContent = lineasPago[idx].nombre;
        });
        lineasPagoContenedor.querySelectorAll('.linea-valor, .linea-recibido').forEach(input => {
            input.addEventListener('focus', () => input.select());
        });
        lineasPagoContenedor.querySelectorAll('.linea-valor').forEach(input => {
            input.addEventListener('input', e => {
                const idx = parseInt(e.target.dataset.idx, 10);
                const valorAnterior = lineasPago[idx].valor;
                lineasPago[idx].valor = leerMontoPago(e.target);
                // Abono inicial en efectivo: mientras el "monto entregado" no se
                // haya cambiado a mano, acompaña al abono (evita digitarlo dos veces).
                if (creditoActivo() && lineasPago[idx].codigo === 'efectivo'
                    && (parseFloat(lineasPago[idx].recibido) || 0) <= (parseFloat(valorAnterior) || 0)) {
                    lineasPago[idx].recibido = lineasPago[idx].valor;
                    const rec = lineasPagoContenedor.querySelector('.linea-recibido[data-idx="' + idx + '"]');
                    if (rec) rec.value = formatear(lineasPago[idx].recibido);
                }
                actualizarFaltante();
                if (lineasPago[idx].codigo === 'efectivo') actualizarLineaEfectivo(idx);
                if (lineasPago[idx].codigo === 'credito') actualizarLineaCredito(idx);
            });
        });
        lineasPagoContenedor.querySelectorAll('.linea-recibido').forEach(input => {
            input.addEventListener('input', e => {
                const idx = parseInt(e.target.dataset.idx, 10);
                lineasPago[idx].recibido = leerMontoPago(e.target);
                actualizarLineaEfectivo(idx);
            });
        });
        lineasPagoContenedor.querySelectorAll('.erp-linea-pago-quitar').forEach(btn => {
            btn.addEventListener('click', e => {
                lineasPago.splice(parseInt(e.currentTarget.dataset.idx, 10), 1);
                renderLineasPago();
            });
        });

        actualizarFaltante();
    }

    function abrirModalConfirmar(evento) {
        if (modalConfirmarEl.hasAttribute('data-venta-exitosa')) return;
        if (!validarAntesDeConfirmar()) {
            evento?.preventDefault();
            return;
        }
        cobroEnCurso = true;
        totalesActuales = recalcularTotales();
        mostrarBloqueoPorCosto(totalesActuales);
        confTotal.textContent = formatear(totalesActuales.total);
        confCantidad.textContent = itemsBody.querySelectorAll('.item-fila').length;
        confCliente.textContent = clienteActual ? clienteActual.nombre : (clienteNombre.textContent || '—');
        confObservaciones.textContent = (observacionesInput && observacionesInput.value.trim()) || '—';

        // Solo despliegue: fecha de hoy (Sale.fecha se asigna sola en el
        // servidor al crear la venta, auto_now_add, no es editable) y el
        // total espejado en el resumen final.
        const confFechaEmision = document.getElementById('confFechaEmision');
        if (confFechaEmision) {
            const hoy = new Date();
            const dd = String(hoy.getDate()).padStart(2, '0');
            const mm = String(hoy.getMonth() + 1).padStart(2, '0');
            confFechaEmision.textContent = `${dd}/${mm}/${hoy.getFullYear()}`;
        }
        const resumenPagoTotal = document.getElementById('resumenPagoTotal');
        if (resumenPagoTotal) resumenPagoTotal.textContent = formatear(totalesActuales.total);

        // Reinicia los métodos de pago en cada apertura (salvo al volver del
        // selector de cliente en una venta a crédito: ahí se conserva lo digitado).
        if (restaurarPagoAlReabrir) {
            restaurarPagoAlReabrir = false;
        } else {
            lineasPago = [];
            if (creditoSwitch) {
                creditoSwitch.checked = false;
                if (creditoVence) creditoVence.value = '';
                limpiarCuotasCredito();
            }
        }
        if (creditoVence) {
            const h = new Date();
            creditoVence.min = h.getFullYear() + '-' + String(h.getMonth() + 1).padStart(2, '0') + '-' + String(h.getDate()).padStart(2, '0');
        }
        avisoSinMetodo.classList.add('d-none');
        avisoPagoIncompleto.classList.add('d-none');
        renderLineasPago();
        if (metodoPagoDictado && metodoPagoSelector && !lineasPago.length) {
            metodoPagoSelector.value = metodoPagoDictado;
            metodoPagoSelector.dispatchEvent(new Event('change'));
            metodoPagoDictado = '';
        }
    }

    if (btnGuardar) {
        // El propio data-bs-toggle ya abre el modal; esto solo bloquea la
        // apertura si faltan datos (cliente/productos).
        btnGuardar.addEventListener('click', function (e) {
            if (!validarAntesDeConfirmar()) {
                e.preventDefault();
                e.stopImmediatePropagation();
            }
        }, true);
    }
    if (modalConfirmarEl) {
        modalConfirmarEl.addEventListener('show.bs.modal', abrirModalConfirmar);
        modalConfirmarEl.addEventListener('hidden.bs.modal', () => { cobroEnCurso = restaurarPagoAlReabrir; });
    }

    if (metodoPagoSelector) {
        metodoPagoSelector.addEventListener('change', () => {
            const boton = metodoPagoSelector.selectedOptions[0];
            metodoPagoSelector.value = '';
            if (!boton?.value || boton.disabled) return;
            const restante = restantePorCubrir();
            if (lineasPago.length >= MAXIMO_LINEAS_PAGO) return;
            avisoSinMetodo.classList.add('d-none');
            const codigo = boton.dataset.metodoCodigo;
            // En venta a crédito el abono arranca en 0 (lo digita el vendedor);
            // en pago normal se propone cubrir lo que falta.
            const valorInicial = creditoActivo() ? 0 : Math.max(restante, 0);
            lineasPago.push({
                id: boton.dataset.metodoId,
                nombre: boton.dataset.metodoNombre,
                codigo: codigo,
                convenio: boton.dataset.convenio === '1',
                admiteMixto: boton.dataset.admiteMixto !== '0',
                campos: Object.fromEntries(['autorizacion', 'voucher', 'beneficiario'].map(
                    campo => [campo, boton.dataset[campo] === '1'],
                )),
                referencias: {},
                valor: valorInicial,
                recibido: codigo === 'efectivo' ? valorInicial : null,
            });
            renderLineasPago();
            if (creditoActivo()) {
                const campo = lineasPagoContenedor.querySelector('.linea-valor[data-idx="' + (lineasPago.length - 1) + '"]');
                if (campo) { campo.focus(); campo.select(); }
            }
        });
    }

    function puedeFinalizarVentaCredito() {
        if (esClienteMostrador(clienteActual)) {
            creditoAvisoCliente.classList.remove('d-none');
            return false;
        }
        for (let idx = 0; idx < lineasPago.length; idx++) {
            const linea = lineasPago[idx];
            if (!(parseFloat(linea.valor) > 0)) {
                avisoPagoIncompleto.textContent = 'Digita el valor de cada abono inicial o quita el método de pago.';
                avisoPagoIncompleto.classList.remove('d-none');
                return false;
            }
            if (linea.codigo === 'efectivo' && (parseFloat(linea.recibido) || 0) < linea.valor) {
                actualizarLineaEfectivo(idx);
                return false;
            }
        }
        const saldo = restantePorCubrir();
        if (saldo <= 0) {
            avisoPagoIncompleto.textContent = 'El abono cubre todo el total: desactiva "Venta a crédito" para cobrarla de contado.';
            avisoPagoIncompleto.classList.remove('d-none');
            return false;
        }
        if (clienteActual.limiteCredito > 0 && clienteActual.cupoDisponible < saldo) {
            avisoPagoIncompleto.textContent = 'El saldo a crédito supera el cupo disponible del cliente (' + formatear(clienteActual.cupoDisponible) + ').';
            avisoPagoIncompleto.classList.remove('d-none');
            return false;
        }
        avisoPagoIncompleto.classList.add('d-none');
        return true;
    }

    function puedeFinalizarVenta() {
        if (cuponAplicado && cuponAplicado.firma !== datosCupon().toString()) {
            avisoPagoIncompleto.textContent = 'El cliente o el carrito cambió. Vuelve a validar el cupón.';
            avisoPagoIncompleto.classList.remove('d-none');
            return false;
        }
        for (const linea of lineasPago) {
            if (!linea.convenio) continue;
            if (!linea.admiteMixto && (creditoActivo() || lineasPago.length > 1)) {
                avisoPagoIncompleto.textContent = linea.nombre + ' solo admite pago individual.';
                avisoPagoIncompleto.classList.remove('d-none');
                return false;
            }
            if (Object.keys(linea.campos).some(campo => linea.campos[campo] && !linea.referencias[campo])) {
                avisoPagoIncompleto.textContent = 'Completa los datos requeridos del convenio ' + linea.nombre + '.';
                avisoPagoIncompleto.classList.remove('d-none');
                return false;
            }
        }
        if (creditoActivo()) return puedeFinalizarVentaCredito();
        if (lineasPago.length === 0) {
            avisoSinMetodo.classList.remove('d-none');
            return false;
        }
        if (lineasPago.some(linea => linea.valor <= 0)) {
            avisoPagoIncompleto.textContent = 'Asigna un valor mayor a cero a cada método o quita los que no uses.';
            avisoPagoIncompleto.classList.remove('d-none');
            return false;
        }
        if (restantePorCubrir() !== 0) {
            avisoPagoIncompleto.textContent = 'La suma de los métodos de pago debe cubrir exactamente el total de la venta.';
            avisoPagoIncompleto.classList.remove('d-none');
            return false;
        }
        for (let idx = 0; idx < lineasPago.length; idx++) {
            const linea = lineasPago[idx];
            if (linea.codigo === 'efectivo' && (parseFloat(linea.recibido) || 0) < linea.valor) {
                actualizarLineaEfectivo(idx);
                return false;
            }
            if (linea.codigo === 'credito') {
                const cupo = clienteActual ? clienteActual.cupoDisponible : 0;
                if (cupo < linea.valor) {
                    actualizarLineaCredito(idx);
                    return false;
                }
            }
        }
        return true;
    }

    function finalizarVenta() {
        if (!puedeFinalizarVenta()) return;
        // Arma los inputs ocultos pago_metodo[]/pago_valor[] justo antes
        // de enviar (ver sales.views.sale_create, que los lee con
        // request.POST.getlist, igual que los ítems de la venta).
        // `pago_metodo` envía el pk del PaymentMethod elegido, no un
        // código fijo: los métodos son configurables por empresa desde
        // Configuración → Métodos de pago.
        pagosHiddenInputs.innerHTML = lineasPago.map(linea =>
            '<input type="hidden" name="pago_metodo" value="' + linea.id + '">' +
            '<input type="hidden" name="pago_valor" value="' + linea.valor + '">' +
            (linea.codigo === 'efectivo'
                ? '<input type="hidden" name="efectivo_recibido" value="' + Number(linea.recibido).toFixed(2) + '">' : '')
        ).join('') + (creditoActivo()
            ? '<input type="hidden" name="venta_credito" value="1">' +
              (creditoVence && creditoVence.value ? '<input type="hidden" name="fecha_vencimiento" value="' + creditoVence.value + '">' : '') +
              camposCuotasCredito()
            : '');
        for (const linea of lineasPago.filter(pago => pago.convenio)) {
            for (const [campo, valor] of Object.entries(linea.referencias)) {
                const input = document.createElement('input');
                input.type = 'hidden';
                input.name = 'pago_' + campo + '_' + linea.id;
                input.value = valor;
                pagosHiddenInputs.appendChild(input);
            }
        }
        form.requestSubmit ? form.requestSubmit() : form.submit();
    }

    if (creditoSwitch) {
        creditoSwitch.addEventListener('change', () => {
            // Al cambiar de modo se reinician las líneas: sus valores (cubrir
            // el total vs. abono inicial) no son intercambiables.
            lineasPago = [];
            avisoPagoIncompleto.textContent = 'La suma de los métodos de pago debe cubrir exactamente el total de la venta.';
            renderLineasPago();
            // Venta a crédito sin cliente real: se abre directo el selector.
            if (creditoActivo() && esClienteMostrador(clienteActual)) abrirSelectorClienteDesdePago();
        });
        if (btnCreditoCliente) btnCreditoCliente.addEventListener('click', abrirSelectorClienteDesdePago);
        if (modalClienteEl) {
            modalClienteEl.addEventListener('hidden.bs.modal', () => {
                if (restaurarPagoAlReabrir && modalConfirmar) modalConfirmar.show();
            });
        }
    }

    if (btnFinalizarVenta) {
        btnFinalizarVenta.addEventListener('click', finalizarVenta);
    }
    if (modalConfirmarEl) {
        // Enter dentro del modal confirma la venta (Esc ya la cierra: es
        // el comportamiento nativo de todo modal Bootstrap).
        modalConfirmarEl.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') {
                e.preventDefault();
                finalizarVenta();
            }
        });
    }

    // ================= Grilla de productos (categorías + paginación) =================
    const productoGrid = document.getElementById('productoGrid');
    const productoPaginacion = document.getElementById('productoPaginacion');
    const categoriaTabs = document.getElementById('categoriaTabs');
    const productoOrden = document.getElementById('productoOrden');
    const botonesVista = [...document.querySelectorAll('[data-vista-productos]')];
    let consultaCatalogo;
    for (const boton of botonesVista) {
        boton.addEventListener('click', () => {
            productoGrid.classList.toggle('pos-productos-lista', boton.dataset.vistaProductos === 'lista');
            for (const opcion of botonesVista) {
                opcion.classList.toggle('active', opcion === boton);
                opcion.setAttribute('aria-pressed', String(opcion === boton));
            }
        });
    }
    productoOrden?.addEventListener('change', () => cargarGrid(1));
    botonMostrarAgotados?.addEventListener('click', () => {
        mostrarAgotados = !mostrarAgotados;
        botonMostrarAgotados.textContent = mostrarAgotados
            ? 'Mostrar solo productos disponibles'
            : 'Mostrar todos los productos';
        cargarGrid(1);
        if (productoResultados.style.display === 'block') buscarProductos();
    });
    const POR_PAGINA = 8;
    let categoriaActual = '';
    let paginaActual = 1;
    let ultimaBusquedaGrid = '';

    function formatearMoneda(valor) {
        const n = Math.round(parseFloat(valor) || 0);
        return n.toLocaleString('es-CO');
    }

    function cargarGrid(pagina) {
        if (!productoGrid) return;
        paginaActual = pagina || 1;
        const params = new URLSearchParams({
            page: paginaActual,
            por_pagina: POR_PAGINA,
            orden: productoOrden?.value || 'nombre',
        });
        if (soloProductosDisponibles()) params.set('solo_disponibles', '1');
        if (categoriaActual) params.set('categoria', categoriaActual);
        if (ultimaBusquedaGrid) params.set('q', ultimaBusquedaGrid);

        productoGrid.innerHTML = '<div class="erp-product-grid-vacio text-muted small py-4 text-center">Cargando productos…</div>';
        consultaCatalogo?.abort();
        consultaCatalogo = new AbortController();
        const {signal} = consultaCatalogo;
        fetch(productosUrl + '?' + params.toString(), {signal})
            .then(r => {
                if (!r.ok) throw new Error('No se pudo consultar el catálogo.');
                return r.json();
            })
            .then(data => { if (!signal.aborted) renderGrid(data); })
            .catch(() => {
                if (signal.aborted) return;
                productoGrid.innerHTML = '<div class="erp-product-grid-vacio text-muted small py-4 text-center">No se pudieron cargar los productos.</div>';
            });
    }

    function renderGrid(data) {
        const resultados = data.resultados || [];
        productoGrid.innerHTML = '';
        if (!resultados.length) {
            productoGrid.innerHTML = '<div class="erp-product-grid-vacio text-muted small py-4 text-center">Sin productos para mostrar.</div>';
            productoPaginacion.innerHTML = '';
            return;
        }
        resultados.forEach(p => {
            const agotado = productoAgotado(p);
            const card = document.createElement('article');
            card.className = 'erp-product-card';
            card.innerHTML =
                '<img class="erp-product-card-img" loading="lazy" alt="">' +
                '<strong class="erp-product-card-stock"></strong>' +
                '<div class="erp-product-card-nombre"></div>' +
                '<div class="erp-product-card-codigo"></div>' +
                '<div class="erp-product-card-precio"></div>' +
                '<button type="button" class="btn btn-sm btn-outline-primary pos-producto-anadir">' +
                    '<i class="bi bi-plus-lg" aria-hidden="true"></i> Añadir</button>';

            const imagen = card.querySelector('img');
            imagen.addEventListener('error', () => { imagen.src = productoGenericoUrl; }, {once: true});
            imagen.src = p.imagen || productoGenericoUrl;
            card.querySelector('.erp-product-card-stock').textContent = p.inventariable === false
                ? 'Servicio' : p.stock + ' ' + (p.unidad_medida || 'UND') + ' en stock';
            card.querySelector('.erp-product-card-nombre').textContent = p.nombre;
            card.querySelector('.erp-product-card-codigo').textContent = 'Código: ' + p.codigo;
            if (p.gastronomia) {
                card.classList.add('erp-product-card-gastronomia');
                card.querySelector('.erp-product-card-stock').hidden = true;
                card.querySelector('.erp-product-card-codigo').textContent = p.descripcion_carta || '';
                if (p.opciones_carta) {
                    const opciones = document.createElement('small');
                    opciones.className = 'erp-product-card-opciones text-body-secondary';
                    opciones.textContent = 'Opciones: ' + p.opciones_carta;
                    card.querySelector('.erp-product-card-codigo').after(opciones);
                }
            }
            card.querySelector('.erp-product-card-precio').textContent = '$ ' + formatearMoneda(p.precio_venta);

            const anadir = card.querySelector('button');
            anadir.disabled = agotado;
            anadir.setAttribute('aria-label', agotado ? 'Agotado: ' + p.nombre : 'Añadir ' + p.nombre);
            if (agotado) {
                anadir.textContent = 'Agotado';
            } else {
                anadir.addEventListener('click', () => agregarProducto(p));
            }
            productoGrid.appendChild(card);
        });

        // Paginación
        const pag = data.paginacion;
        productoPaginacion.innerHTML = '';
        if (pag && pag.paginas > 0) {
            const info = document.createElement('span');
            info.className = 'erp-pagination-info';
            info.textContent = 'Mostrando ' + resultados.length + ' de ' + pag.total + ' productos';
            productoPaginacion.appendChild(info);

            const nav = document.createElement('div');
            nav.className = 'erp-pagination-nav';

            const btnPrev = document.createElement('button');
            btnPrev.type = 'button';
            btnPrev.className = 'erp-page-btn';
            btnPrev.innerHTML = '<i class="bi bi-chevron-left"></i>';
            btnPrev.disabled = pag.page <= 1;
            btnPrev.addEventListener('click', () => cargarGrid(pag.page - 1));
            nav.appendChild(btnPrev);

            const totalPaginas = pag.paginas;
            const actual = pag.page;
            const paginasAMostrar = new Set([1, totalPaginas, actual, actual - 1, actual + 1]);
            let anterior = 0;
            paginasAMostrar.forEach(numero => {
                if (numero < 1 || numero > totalPaginas) return;
            });
            Array.from(paginasAMostrar).filter(n => n >= 1 && n <= totalPaginas).sort((a, b) => a - b).forEach(numero => {
                if (anterior && numero - anterior > 1) {
                    const puntos = document.createElement('span');
                    puntos.className = 'erp-page-dots';
                    puntos.textContent = '…';
                    nav.appendChild(puntos);
                }
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'erp-page-btn' + (numero === actual ? ' active' : '');
                btn.textContent = numero;
                btn.addEventListener('click', () => cargarGrid(numero));
                nav.appendChild(btn);
                anterior = numero;
            });

            const btnNext = document.createElement('button');
            btnNext.type = 'button';
            btnNext.className = 'erp-page-btn';
            btnNext.innerHTML = '<i class="bi bi-chevron-right"></i>';
            btnNext.disabled = pag.page >= totalPaginas;
            btnNext.addEventListener('click', () => cargarGrid(pag.page + 1));
            nav.appendChild(btnNext);

            productoPaginacion.appendChild(nav);
        }
    }

    if (categoriaTabs) {
        categoriaTabs.querySelectorAll('.erp-category-tab').forEach(tab => {
            tab.addEventListener('click', () => {
                categoriaTabs.querySelectorAll('.erp-category-tab').forEach(t => t.classList.remove('active'));
                tab.classList.add('active');
                categoriaActual = tab.dataset.categoria || '';
                cargarGrid(1);
            });
        });
    }

    // El mismo buscador principal también filtra la grilla (sin perder el
    // autocompletado/escaneo que ya tenía).
    if (productoBuscar) {
        productoBuscar.addEventListener('input', debounce(() => {
            ultimaBusquedaGrid = productoBuscar.value.trim();
            cargarGrid(1);
        }, 300));
    }

    if (botonMostrarAgotados) botonMostrarAgotados.hidden = esCotizacion();
    if (productoGrid) {
        cargarGrid(1);
    }

    form.addEventListener('pos:documento-cambiado', () => {
        if (botonMostrarAgotados) botonMostrarAgotados.hidden = esCotizacion();
        cargarGrid(1);
        if (productoBuscar.value) buscarProductos();
    });

    const vozFormulario = document.getElementById('posVozFormulario');
    const vozTexto = document.getElementById('posVozTexto');
    const vozEstado = document.getElementById('posVozEstado');
    const vozBoton = document.getElementById('posVozGrabar');
    const vozModal = document.getElementById('posVoz');
    let reconocimiento, esperaVoz, consultaVoz;

    function detenerReconocimiento() {
        clearTimeout(esperaVoz);
        const activo = reconocimiento;
        reconocimiento = null;
        activo?.abort();
    }

    vozBoton?.addEventListener('click', () => {
        const Reconocer = window.SpeechRecognition || window.webkitSpeechRecognition;
        if (!Reconocer) {
            vozEstado.textContent = 'Tu navegador no ofrece dictado directo. Puedes escribir el comando o usar el micrófono del teclado.';
            vozTexto.focus();
            return;
        }
        if (reconocimiento) return;
        try {
            const activo = new Reconocer();
            reconocimiento = activo;
            activo.lang = 'es-CO';
            activo.onresult = evento => {
                if (reconocimiento !== activo) return;
                vozTexto.value = evento.results[0][0].transcript.slice(0, vozTexto.maxLength);
                detenerReconocimiento();
                vozEstado.textContent = 'Revisa el texto y pulsa Aplicar al carrito.';
            };
            activo.onerror = () => {
                if (reconocimiento !== activo) return;
                detenerReconocimiento();
                vozEstado.textContent = 'No se pudo usar el micrófono. Puedes escribir el comando.';
            };
            activo.onend = () => {
                if (reconocimiento !== activo) return;
                reconocimiento = null;
                clearTimeout(esperaVoz);
                vozEstado.textContent = 'El micrófono se detuvo. Puedes intentar de nuevo o escribir.';
            };
            activo.start();
            vozEstado.textContent = 'Escuchando…';
            esperaVoz = setTimeout(() => {
                detenerReconocimiento();
                vozEstado.textContent = 'Terminó el tiempo de escucha. Intenta de nuevo o escribe el comando.';
            }, 15000);
        } catch {
            reconocimiento = null;
            vozEstado.textContent = 'No se pudo iniciar el micrófono. Puedes escribir el comando.';
        }
    });
    vozModal?.addEventListener('hide.bs.modal', () => {
        detenerReconocimiento();
        consultaVoz?.abort();
        vozEstado.textContent = '';
    });
    function normalizarReferenciaVoz(texto) {
        return texto.toLocaleLowerCase('es-CO').normalize('NFD').replace(/\p{M}/gu, '')
            .replace(/\bequis\s*(\d+)\b/g, 'x$1').replace(/[^a-z0-9]+/g, ' ').trim();
    }

    function filaParaVoz(referencia) {
        const objetivo = normalizarReferenciaVoz(referencia);
        const filas = [...productosCarrito];
        if ((!objetivo && filas.length === 1) || ['ultimo', 'ultimo producto'].includes(objetivo)) {
            if (filas.length) return filas[filas.length - 1];
        }
        const exactas = filas.filter(([, p]) => [p.nombre, p.codigo].some(texto =>
            normalizarReferenciaVoz(String(texto || '')) === objetivo));
        const coincidencias = exactas.length ? exactas : filas.filter(([, p]) => objetivo &&
            normalizarReferenciaVoz(p.nombre).includes(objetivo));
        if (coincidencias.length !== 1) {
            throw new Error('Indica el código o un nombre que identifique un solo producto del carrito.');
        }
        return coincidencias[0];
    }

    function aplicarEdicionPorVoz(edicion) {
        const tipo = edicion.tipo;
        if (tipo === 'cambiar_metodo_pago') {
            if (documentoTipo?.value && documentoTipo.value !== 'pos') {
                throw new Error('Selecciona el método de pago en una venta POS.');
            }
            const metodo = normalizarReferenciaVoz(edicion.metodo_pago);
            const opciones = [...(metodoPagoSelector?.options || [])].filter(opcion => opcion.value &&
                [opcion.dataset.metodoNombre, opcion.dataset.metodoCodigo].some(texto =>
                    normalizarReferenciaVoz(texto || '') === metodo));
            if (opciones.length !== 1) throw new Error('Indica un método de pago activo, tal como aparece en el POS.');
            metodoPagoDictado = opciones[0].value;
            return 'Método preparado para el cobro: ' + opciones[0].dataset.metodoNombre;
        }
        if (tipo === 'aplicar_descuento' || tipo === 'cambiar_total') {
            if (cuponCodigo?.value) throw new Error('Quita el cupón activo antes de cambiar el descuento.');
            let descuento = Number(edicion.descuento);
            if (tipo === 'cambiar_total') {
                const {subtotal} = recalcularTotales();
                const total = Number(edicion.total);
                if (!subtotal || total > subtotal) throw new Error('El total debe poder alcanzarse con un descuento.');
                const centavos = Math.round(subtotal * 100);
                const solicitado = Math.round(total * 100);
                const puntos = Math.round((centavos - solicitado) * 10000 / centavos);
                const numerador = centavos * puntos;
                const base = Math.floor(numerador / 10000);
                const resto = numerador % 10000;
                const rebaja = base + Number(resto > 5000 || (resto === 5000 && base % 2 === 1));
                if (centavos - rebaja !== solicitado) throw new Error('Ese total no coincide exactamente con un descuento de dos decimales. Ajusta el precio o indica un porcentaje.');
                descuento = puntos / 100;
            }
            descPctInput.value = descuento;
            descPctInput.dispatchEvent(new Event('input'));
            return 'Descuento aplicado: ' + descuento.toLocaleString('es-CO') + ' %';
        }
        if (tipo === 'limpiar_carrito' || tipo === 'eliminar_producto') {
            const filas = tipo === 'limpiar_carrito' ? [...productosCarrito.keys()] : [filaParaVoz(edicion.producto)[0]];
            if (!filas.length) throw new Error('El carrito ya está vacío.');
            vozModal.addEventListener('hidden.bs.modal', () => {
                solicitarEliminacion(filas, document.querySelector('[data-bs-target="#posVoz"]'));
            }, {once: true});
            return null;
        }
        const [fila, producto] = filaParaVoz(edicion.producto);
        if (tipo === 'cambiar_precio') {
            const campo = fila.querySelector('.precio');
            const selector = fila.querySelector('.precio-tipo');
            selector.value = 'personalizado';
            selector.dispatchEvent(new Event('change'));
            campo.value = edicion.precio;
            campo.dispatchEvent(new Event('input'));
            return producto.nombre + ' · Precio: ' + formatear(Number(edicion.precio));
        }
        if (tipo !== 'cambiar_cantidad') throw new Error('La acción dictada no está disponible.');
        const cantidad = Number(edicion.cantidad);
        const campo = fila.querySelector('.cantidad');
        if ((esCotizacion() || producto.unidad_medida === 'UND') && !Number.isInteger(cantidad)) {
            throw new Error('Este documento o producto requiere cantidades enteras.');
        }
        if (cantidad < Number(campo.min) || (!esCotizacion() && producto.inventariable !== false &&
            cantidad > Number(fila.dataset.stock))) {
            throw new Error('La cantidad está fuera del rango permitido por el inventario.');
        }
        campo.value = cantidad;
        campo.dispatchEvent(new Event('input'));
        return producto.nombre + ' · Cantidad: ' + cantidad;
    }

    vozFormulario?.addEventListener('submit', async evento => {
        evento.preventDefault();
        const aplicar = vozFormulario.querySelector('[type="submit"]');
        if (!puedeQuitarProductos() || aplicar.disabled) return;
        detenerReconocimiento();
        const consulta = new AbortController();
        consultaVoz = consulta;
        let expiro = false;
        const limite = setTimeout(() => {
            expiro = true;
            consulta.abort();
        }, 35000);
        const tipoOriginal = documentoTipo?.value;
        const clienteOriginal = clienteSelect.value;
        aplicar.disabled = true;
        vozBoton.disabled = true;
        vozEstado.textContent = 'Interpretando…';
        try {
            const respuesta = await fetch(form.dataset.vozUrl, {
                method: 'POST', signal: consulta.signal, headers: {
                    'Content-Type': 'application/json', 'X-CSRFToken': form.elements.csrfmiddlewaretoken.value,
                }, body: JSON.stringify({comando: vozTexto.value}),
            });
            if (!(respuesta.headers.get('content-type') || '').includes('application/json')) {
                throw new Error('No se pudo abrir el asistente. Revisa la sesión y los permisos.');
            }
            const datos = await respuesta.json();
            if (!respuesta.ok) throw new Error(datos.error);
            const productos = datos.productos ?? [datos];
            const resueltos = await Promise.all(productos.map(async linea => ({
                linea,
                producto: (await buscarCodigo(linea.codigo, consulta.signal)).find(p => p.id === linea.producto_id),
            })));
            if (consulta.signal.aborted) throw new Error('Consulta cancelada.');
            if (!vozModal.classList.contains('show')) return;
            if (!puedeQuitarProductos() || documentoTipo?.value !== tipoOriginal || clienteSelect.value !== clienteOriginal) {
                throw new Error('El POS cambió mientras se interpretaba el comando. Intenta de nuevo.');
            }
            if (datos.edicion) {
                const mensaje = aplicarEdicionPorVoz(datos.edicion);
                vozTexto.value = '';
                bootstrap.Modal.getInstance(vozModal)?.hide();
                if (mensaje) window.erpToast(mensaje, 'success');
                return;
            }
            const cambios = resueltos.map(({linea, producto}) => {
                if (!producto || productoAgotado(producto)) throw new Error(producto ? producto.nombre + ' no está disponible para esta venta.' : 'Un producto del comando ya no está disponible.');
                const fila = itemsBody.querySelector('.prod-id[value="' + producto.id + '"]')?.closest('tr');
                const cantidad = Number(linea.cantidad);
                const anterior = Number(fila?.querySelector('.cantidad').value || 0);
                const nueva = Number((anterior + cantidad).toFixed(3));
                if ((esCotizacion() || producto.unidad_medida === 'UND') && !Number.isInteger(cantidad)) {
                    throw new Error('Este documento o producto requiere cantidades enteras.');
                }
                if (!esCotizacion() && producto.inventariable !== false && nueva > Number(producto.stock)) {
                    throw new Error('No hay stock suficiente para esa cantidad.');
                }
                if (fila && linea.precio !== null && Number(fila.querySelector('.precio').value) !== Number(linea.precio)) {
                    throw new Error('El producto ya está en el carrito con otro precio. Ajusta la fila antes de agregar más.');
                }
                return {fila, producto, linea, nueva, cantidad};
            });
            for (const {fila, producto, linea, nueva} of cambios) {
                if (!fila) {
                    agregarProducto(producto, {
                        cantidad: nueva, modo: linea.precio === null ? 'venta' : 'personalizado', precio: linea.precio,
                    });
                } else {
                    const entrada = fila.querySelector('.cantidad');
                    entrada.value = nueva;
                    entrada.dispatchEvent(new Event('input'));
                }
            }
            if (datos.cliente) seleccionarCliente(datos.cliente);
            recalcularTotales();
            vozTexto.value = '';
            vozEstado.textContent = '';
            bootstrap.Modal.getInstance(vozModal)?.hide();
            const resumen = cambios.map(({producto, cantidad}) => cantidad + ' × ' + producto.nombre);
            if (datos.cliente) resumen.push('Cliente: ' + datos.cliente.nombre);
            window.erpToast(resumen.join(' · '), 'success');
        } catch (error) {
            if (!vozModal.classList.contains('show') || (consulta.signal.aborted && !expiro)) return;
            vozEstado.textContent = expiro ? 'El comando tardó demasiado. Intenta de nuevo.' :
                (error.message || 'No se pudo aplicar el comando.');
            window.erpToast(vozEstado.textContent, 'warning');
        } finally {
            clearTimeout(limite);
            consultaVoz = null;
            aplicar.disabled = false;
            vozBoton.disabled = false;
        }
    });

    // ================= Atajos de teclado =================
    function ejecutarAtajo(nombre, boton) {
        if (nombre === 'buscar' || nombre === 'codigo') {
            productoBuscar && productoBuscar.focus();
        } else if (nombre === 'cliente') {
            clienteBuscar && clienteBuscar.focus();
        } else if (nombre === 'limpiar') {
            solicitarEliminacion([...itemsBody.querySelectorAll('.item-fila')], boton);
        }
    }

    document.querySelectorAll('[data-atajo]').forEach(btn => {
        btn.addEventListener('click', () => ejecutarAtajo(btn.dataset.atajo, btn));
    });

    document.addEventListener('keydown', function (e) {
        if (document.querySelector('.modal.show')) return;
        const enCampoTexto = ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName);

        if (e.key === 'F2') { e.preventDefault(); ejecutarAtajo('buscar'); }
        else if (e.key === 'F3') { e.preventDefault(); ejecutarAtajo('cliente'); }
        else if (e.key === 'F4') { e.preventDefault(); ejecutarAtajo('codigo'); }
        else if (e.key === 'F10') { e.preventDefault(); ejecutarAtajo('limpiar'); }
        else if (e.key === 'F9') {
            e.preventDefault();
            if (!documentoTipo || documentoTipo.value === 'pos') btnGuardar?.click();
            else form.requestSubmit();
        }
        else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
            e.preventDefault();
            form.requestSubmit ? form.requestSubmit() : form.submit();
        }
        // No interferir con Enter dentro de campos de texto normales
        // (el escaneo de código de barras ya maneja su propio Enter).
        void enCampoTexto;
    });

    if (cuentaCheckout) {
        let cuentaLineas = [];
        try { cuentaLineas = JSON.parse(document.getElementById('posCuentaLineas')?.textContent || '[]'); } catch { cuentaLineas = []; }
        cuentaLineas.forEach(linea => agregarProducto(linea, {
            cantidad: linea.cantidad, modo: 'personalizado', precio: linea.precio_venta, descuento: '0',
        }));
        cobroEnCurso = true;
        itemsBody.querySelectorAll('.cantidad, .precio, .descuento').forEach(campo => { campo.readOnly = true; });
        itemsBody.querySelectorAll('.precio-tipo').forEach(campo => { campo.style.pointerEvents = 'none'; campo.tabIndex = -1; });
        document.getElementById('id_descuento_porcentaje')?.setAttribute('readonly', 'readonly');
        const observaciones = form.querySelector('[name="observaciones"]');
        if (observaciones) observaciones.readOnly = true;
    } else {
        restaurarCarrito();
    }
    restaurandoCarrito = false;
    recalcularTotales();
})();

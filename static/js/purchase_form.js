/**
 * purchase_form.js — Lógica de la pantalla "Nueva compra" (Fase 3: ya
 * con el diseño visual definitivo, misma lógica de Fase 2).
 *
 * Mismo patrón general que sale_form.js (arrays paralelos de ítems,
 * recálculo en el cliente que el servidor vuelve a validar y es la
 * fuente de verdad final), adaptado a los campos de una compra:
 * costo_unitario en vez de precio_unitario, proveedor en vez de
 * cliente, sin validación de stock (una compra *aumenta* stock).
 */
(function () {
    const form = document.getElementById('compraForm');
    if (!form) return;

    const selectorIva = form.elements.costos_incluyen_iva;
    const proveedoresUrl = form.dataset.proveedoresUrl;
    const productosUrl = form.dataset.productosUrl;
    const productoGenericoUrl = form.dataset.imagenGenericaUrl;
    let facturaOCR;

    function debounce(fn, espera) {
        let temporizador;
        return function (...args) {
            clearTimeout(temporizador);
            temporizador = setTimeout(() => fn.apply(this, args), espera);
        };
    }

    function formatearMoneda(valor, decimales = 0) {
        return Number(valor || 0).toLocaleString('es-CO', {maximumFractionDigits: decimales});
    }

    // ================= Proveedor =================
    const proveedorBuscar = document.getElementById('proveedorBuscar');
    const proveedorResultados = document.getElementById('proveedorResultados');
    const proveedorSelect = document.getElementById('id_proveedor');
    const proveedorChip = document.getElementById('proveedorSeleccionado');
    const proveedorNombre = document.getElementById('proveedorNombre');
    const proveedorDetalle = document.getElementById('proveedorDetalle');
    const proveedorLimpiar = document.getElementById('proveedorLimpiar');

    const buscarProveedores = debounce(function () {
        const q = proveedorBuscar.value.trim();
        if (q.length < 2) { proveedorResultados.style.display = 'none'; return; }
        fetch(proveedoresUrl + '?q=' + encodeURIComponent(q))
            .then(r => r.json())
            .then(data => {
                proveedorResultados.innerHTML = '';
                (data.resultados || []).forEach(p => {
                    const item = document.createElement('button');
                    item.type = 'button';
                    item.className = 'list-group-item list-group-item-action';
                    item.innerHTML = '<strong></strong><br><small class="text-muted"></small>';
                    item.querySelector('strong').textContent = p.nombre;
                    item.querySelector('small').textContent =
                        (p.documento || '') + (p.ciudad ? ' · ' + p.ciudad : '');
                    item.addEventListener('click', () => seleccionarProveedor(p));
                    proveedorResultados.appendChild(item);
                });
                proveedorResultados.style.display = (data.resultados || []).length ? 'block' : 'none';
            });
    }, 300);

    function seleccionarProveedor(p) {
        if (proveedorSelect.options && !Array.from(proveedorSelect.options).some(opcion => opcion.value === String(p.id))) {
            proveedorSelect.add(new Option(p.nombre, p.id));
        }
        proveedorSelect.value = p.id;
        facturaOCR?.actualizarProveedor();
        proveedorBuscar.value = '';
        proveedorResultados.style.display = 'none';

        proveedorNombre.textContent = p.nombre;
        let detalle = p.documento ? 'NIT/Doc: ' + p.documento : '';
        if (p.condicion_pago_dias) detalle += (detalle ? ' · ' : '') + 'Plazo: ' + p.condicion_pago_dias + ' días';
        if (parseFloat(p.cupo_credito) > 0) detalle += (detalle ? ' · ' : '') + 'Cupo: $' + formatearMoneda(p.cupo_credito);
        proveedorDetalle.textContent = detalle;
        proveedorChip.classList.remove('d-none');
        proveedorChip.classList.add('d-flex');
    }

    if (proveedorLimpiar) {
        proveedorLimpiar.addEventListener('click', () => {
            proveedorSelect.value = '';
            proveedorChip.classList.add('d-none');
            proveedorChip.classList.remove('d-flex');
        });
    }

    if (proveedorBuscar) {
        proveedorBuscar.addEventListener('input', buscarProveedores);
        document.addEventListener('click', (e) => {
            if (!proveedorResultados.contains(e.target) && e.target !== proveedorBuscar) {
                proveedorResultados.style.display = 'none';
            }
        });
    }

    // ================= Productos / carrito =================
    const productoBuscar = document.getElementById('productoBuscar');
    const productoResultados = document.getElementById('productoResultados');
    const itemsBody = document.getElementById('itemsBody');
    const filaVacia = document.getElementById('filaVacia');
    const filaTemplate = document.getElementById('filaItemTemplate');

    function toggleVacia() {
        const hayFilas = itemsBody.querySelectorAll('.item-fila').length > 0;
        if (filaVacia) filaVacia.style.display = hayFilas ? 'none' : '';
    }

    function recalcularFila(fila) {
        const cantidad = parseFloat(fila.querySelector('.cantidad').value) || 0;
        const costo = parseFloat(fila.querySelector('.costo').value) || 0;
        const descuento = parseFloat(fila.querySelector('.descuento').value) || 0;
        const subtotal = cantidadesInventario.importeLinea(cantidad, costo, descuento);
        fila.querySelector('.subtotal-celda').textContent = '$ ' + formatearMoneda(subtotal, 2);
        return subtotal;
    }

    function redondearDivision(numerador, divisor, mitadArriba = true) {
        const cociente = numerador / divisor;
        const restoDoble = (numerador % divisor) * 2n;
        const subir = restoDoble > divisor || (restoDoble === divisor && (mitadArriba || cociente % 2n === 1n));
        return cociente + BigInt(subir);
    }

    function puntosPorcentaje(valor) {
        return BigInt(Math.round(Math.max(0, Math.min(100, Number(valor) || 0)) * 100));
    }

    function recalcularTotales() {
        const costosIncluyenIva = selectorIva?.value === '1';
        const filas = Array.from(itemsBody.querySelectorAll('.item-fila'));
        const importes = filas.map(fila => BigInt(Math.round(recalcularFila(fila) * 100)));
        const bruto = importes.reduce((suma, importe) => suma + importe, 0n);
        const descuentoPct = puntosPorcentaje(document.getElementById('id_descuento_porcentaje').value);
        const ivaGeneral = puntosPorcentaje(document.getElementById('id_iva_porcentaje').value);
        const descuento = redondearDivision(bruto * descuentoPct, 10000n, costosIncluyenIva);
        const neto = bruto - descuento;
        let ivaCentavos = 0n;
        let otrosCentavos = 0n;

        if (filas.some(fila => fila.querySelector('.iva-item').value !== '' ||
                Number(fila.querySelector('.otro-impuesto-item').value))) {
            let acumulado = 0n;
            let asignado = 0n;
            filas.forEach((fila, indice) => {
                acumulado += importes[indice];
                const nuevo = bruto ? redondearDivision(acumulado * neto, bruto) : 0n;
                const importe = nuevo - asignado;
                asignado = nuevo;

                const entrada = fila.querySelector('.iva-item').value;
                const iva = entrada === '' ? ivaGeneral : puntosPorcentaje(entrada);
                const otro = puntosPorcentaje(fila.querySelector('.otro-impuesto-item').value);
                const divisor = costosIncluyenIva ? 10000n + iva + otro : 10000n;
                let otroCalculado = redondearDivision(importe * otro, divisor);
                if (costosIncluyenIva && iva) {
                    const impuestos = importe - redondearDivision(importe * 10000n, divisor);
                    otroCalculado = otroCalculado > impuestos ? impuestos : otroCalculado;
                    ivaCentavos += impuestos - otroCalculado;
                } else {
                    ivaCentavos += redondearDivision(importe * iva, divisor);
                }
                otrosCentavos += otroCalculado;
            });
        } else if (costosIncluyenIva) {
            ivaCentavos = neto - redondearDivision(neto * 10000n, 10000n + ivaGeneral);
        } else {
            ivaCentavos = redondearDivision(neto * ivaGeneral, 10000n, false);
        }

        const totalCentavos = costosIncluyenIva ? neto : neto + ivaCentavos + otrosCentavos;
        const subtotal = Number(bruto) / 100;
        const descuentoValor = Number(descuento) / 100;
        const baseGravable = Number(totalCentavos - ivaCentavos - otrosCentavos) / 100;
        const ivaValor = Number(ivaCentavos) / 100;
        const otros = Number(otrosCentavos) / 100;
        const total = Number(totalCentavos) / 100;

        document.getElementById('encabezadoCosto').textContent = costosIncluyenIva ? 'Costo unit. con IVA' : 'Costo unit. sin IVA';
        document.getElementById('etiquetaSubtotal').textContent = costosIncluyenIva ? 'Subtotal con IVA' : 'Subtotal';
        document.getElementById('etiquetaIva').textContent = costosIncluyenIva ? 'IVA incluido' : 'IVA';
        const resumenBase = document.getElementById('resumenBase');
        const fmt = (n) => '$ ' + formatearMoneda(n, resumenBase ? 2 : 0);
        if (resumenBase) resumenBase.textContent = fmt(baseGravable);
        document.getElementById('resumenSubtotal').textContent = fmt(subtotal);
        document.getElementById('resumenDescuento').textContent = '- ' + fmt(descuentoValor);
        document.getElementById('resumenIva').textContent = fmt(ivaValor);
        const resumenOtros = document.getElementById('resumenOtrosImpuestos');
        if (resumenOtros) resumenOtros.textContent = fmt(otros);
        document.getElementById('resumenTotal').textContent = fmt(total);
        const destacado = document.getElementById('compraTotalDestacado');
        if (destacado) destacado.textContent = '$ ' + formatearMoneda(total, 2);
        facturaOCR?.actualizarTotal(total);
        facturaOCR?.paginar();
    }

    function vincularImpuestos(fila, producto) {
        const iva = fila.querySelector('.iva-item');
        if (!iva) return;
        const otro = fila.querySelector('.otro-impuesto-item');
        iva.value = producto.iva_compra ?? '';
        otro.value = producto.otro_impuesto ?? 0;
        iva.addEventListener('input', recalcularTotales);
        otro.addEventListener('input', recalcularTotales);
    }

    function informarProducto(fila, producto) {
        fila.querySelector('.nombre-prod').textContent = producto.nombre;
        const detalle = producto.inventariable === false ? 'Servicio'
            : producto.stock === undefined ? (producto.unidad_medida || 'UND')
            : 'Stock actual: ' + producto.stock + ' ' + (producto.unidad_medida || 'UND');
        fila.querySelector('.codigo-prod').textContent = producto.codigo + ' · ' + detalle;
        const editar = fila.querySelector('.editar-prod');
        if (editar) editar.href = editar.getAttribute('href').replace('/0/editar/', '/' + producto.id + '/editar/');
    }

    let actualizarAlVolver = false;
    form.addEventListener('click', evento => {
        if (evento.target.closest('.editar-prod')) actualizarAlVolver = true;
    });
    window.addEventListener('focus', async () => {
        if (!actualizarAlVolver) return;
        actualizarAlVolver = false;
        const filas = new Map([...itemsBody.querySelectorAll('.item-fila')].map(f => [Number(f.querySelector('.prod-id').value), f]));
        if (!filas.size) return;
        try {
            const response = await fetch(productosUrl + '?' + new URLSearchParams({ids: [...filas.keys()].join(',')}));
            if (!response.ok) return;
            const {resultados} = await response.json();
            resultados.forEach(producto => {
                const fila = filas.get(producto.id);
                if (fila && fila.isConnected) {
                    informarProducto(fila, producto);
                    cantidadesInventario.configurar(fila.querySelector('.cantidad'), producto.unidad_medida);
                }
            });
        } catch {
            // Los cambios del producto se validan también al guardar el documento.
        }
    });

    let elegirParaFactura = null;

    function agregarProducto(p) {
        if (elegirParaFactura) {
            const {fila, alVincular} = elegirParaFactura;
            cerrarProductos();
            productoBuscar.value = '';
            asignarProductoOCR(fila, p);
            alVincular(p);
            return;
        }
        const existente = [...itemsBody.querySelectorAll('.item-fila .prod-id[value="' + p.id + '"]')]
            .find(campo => campo.closest('tr').querySelector('.destino-item').value !== '1');
        if (existente) {
            const fila = existente.closest('tr');
            const cant = fila.querySelector('.cantidad');
            cantidadesInventario.mover(cant, 1);
            cant.dispatchEvent(new Event('input', {bubbles: true}));
            cerrarProductos();
            productoBuscar.value = '';
            return;
        }

        const clon = filaTemplate.content.cloneNode(true);
        const fila = clon.querySelector('tr');
        fila.querySelector('.nombre-prod').textContent = p.nombre;
        informarProducto(fila, p);
        fila.querySelector('.prod-id').value = p.id;
        fila.querySelector('.costo').value = '0';
        vincularImpuestos(fila, p);
        const img = fila.querySelector('.erp-cart-item-img');
        if (img && p.imagen) { img.src = p.imagen; }

        const qtyInput = fila.querySelector('.cantidad');
        cantidadesInventario.configurar(qtyInput, p.unidad_medida);
        fila.querySelector('.qty-dec').addEventListener('click', () => {
            cantidadesInventario.mover(qtyInput, -1);
            qtyInput.dispatchEvent(new Event('input', {bubbles: true}));
        });
        fila.querySelector('.qty-inc').addEventListener('click', () => {
            cantidadesInventario.mover(qtyInput, 1);
            qtyInput.dispatchEvent(new Event('input', {bubbles: true}));
        });

        qtyInput.addEventListener('input', () => { recalcularFila(fila); recalcularTotales(); });
        fila.querySelector('.costo').addEventListener('input', () => { recalcularFila(fila); recalcularTotales(); });
        fila.querySelector('.descuento').addEventListener('input', () => { recalcularFila(fila); recalcularTotales(); });
        fila.querySelector('.quitar').addEventListener('click', () => { fila.remove(); toggleVacia(); recalcularTotales(); });

        if (filaVacia) filaVacia.style.display = 'none';
        itemsBody.appendChild(fila);
        recalcularFila(fila);
        recalcularTotales();

        cerrarProductos();
        productoBuscar.value = '';
    }

    const placeholderProductos = productoBuscar?.placeholder;
    let productosAbiertos = false;
    let versionProductos = 0;

    function cerrarProductos() {
        elegirParaFactura = null;
        if (productoBuscar) productoBuscar.placeholder = placeholderProductos;
        productosAbiertos = false;
        ++versionProductos;
        productoResultados.style.display = 'none';
    }

    function crearResultadoProducto(p) {
        const item = document.createElement('button');
        item.type = 'button';
        item.className = 'list-group-item list-group-item-action';
        item.innerHTML = '<div class="d-flex align-items-center gap-2">' +
            '<img alt="" style="width:32px;height:32px;object-fit:contain;background:var(--erp-app-bg,#F6F8FA);border-radius:6px;padding:2px;">' +
            '<div><strong></strong><br><small class="text-muted"></small></div></div>';
        item.querySelector('img').src = p.imagen || productoGenericoUrl;
        item.querySelector('strong').textContent = p.nombre;
        item.querySelector('small').textContent =
            p.codigo + ' · Stock: ' + p.stock + ' ' + (p.unidad_medida || 'UND') + ' · Último costo: $' + formatearMoneda(p.precio_compra) +
            ' · Costo promedio: $' + formatearMoneda(p.costo_promedio, 2);
        item.addEventListener('click', () => agregarProducto(p));
        return item;
    }

    async function cargarProductos(pagina, version) {
        const parametros = new URLSearchParams({q: productoBuscar.value.trim(), page: pagina});
        try {
            const respuesta = await fetch(productosUrl + '?' + parametros);
            if (!respuesta.ok) throw new Error();
            const data = await respuesta.json();
            if (version !== versionProductos) return;
            productoResultados.querySelector('[data-mas-productos]')?.remove();
            for (const p of data.resultados) {
                productoResultados.appendChild(crearResultadoProducto(p));
            }
            if (data.pagina_siguiente) {
                const boton = document.createElement('button');
                boton.type = 'button';
                boton.className = 'list-group-item list-group-item-action text-primary';
                boton.dataset.masProductos = '';
                boton.textContent = 'Cargar más productos';
                boton.addEventListener('click', () => {
                    boton.disabled = true;
                    cargarProductos(data.pagina_siguiente, version);
                });
                productoResultados.appendChild(boton);
            }
            productoResultados.style.display = productoResultados.childElementCount ? 'block' : 'none';
        } catch {
            if (version !== versionProductos) return;
            const boton = productoResultados.querySelector('[data-mas-productos]');
            if (boton) {
                boton.disabled = false;
                boton.textContent = 'Reintentar carga';
            } else cerrarProductos();
        }
    }

    const buscarProductos = debounce(version => {
        if (version === versionProductos) cargarProductos(1, version);
    }, 300);

    const compraEscanear = document.getElementById('compraEscanearCodigo');
    compraEscanear?.addEventListener('click', () => {
        window.posAbrirCamara(compraEscanear, async codigo => {
            compraEscanear.disabled = true;
            try {
                const parametros = new URLSearchParams({q: codigo, codigo_barras_exacto: '1'});
                const respuesta = await fetch(productosUrl + '?' + parametros);
                if (!respuesta.ok) throw new Error('No se pudo consultar el catálogo.');
                const {resultados} = await respuesta.json();
                if (!resultados.length) throw new Error('El código no está registrado en el catálogo de esta empresa.');
                if (resultados.length > 1) throw new Error('Hay varios productos con ese código. Selecciónalo manualmente.');
                agregarProducto(resultados[0]);
                window.erpToast('Producto seleccionado: ' + resultados[0].nombre, 'success');
            } catch (error) {
                window.erpToast(error.message || 'No se pudo añadir el producto.', 'warning');
            } finally {
                compraEscanear.disabled = false;
            }
        });
    });

    if (productoBuscar) {
        const abrirProductos = () => {
            if (productosAbiertos) return;
            productosAbiertos = true;
            productoResultados.replaceChildren();
            cargarProductos(1, ++versionProductos);
        };
        productoBuscar.addEventListener('focus', abrirProductos);
        productoBuscar.addEventListener('click', abrirProductos);
        productoBuscar.addEventListener('input', () => {
            productosAbiertos = true;
            productoResultados.replaceChildren();
            productoResultados.style.display = 'none';
            buscarProductos(++versionProductos);
        });
        productoBuscar.addEventListener('keydown', e => {
            if (e.key === 'Escape') cerrarProductos();
        });
        document.addEventListener('click', e => {
            if (!productoResultados.contains(e.target) && e.target !== productoBuscar &&
                    !e.target.closest('.ocr-vincular, #compraEscanearCodigo, #posCamara')) cerrarProductos();
        });
    }

    const abrirProductoRapido = document.getElementById('abrirProductoRapido');
    const modalRapido = document.getElementById('productoRapidoModal');
    function asignarProductoOCR(fila, producto) {
        informarProducto(fila, producto);
        fila.querySelector('.prod-id').value = producto.id;
        const editar = fila.querySelector('.editar-prod');
        if (editar) editar.hidden = false;
        cantidadesInventario.configurar(fila.querySelector('.cantidad'), producto.unidad_medida);
        recalcularTotales();
    }

    function vincularProductoOCR(fila, datos, alVincular) {
        cerrarProductos();
        elegirParaFactura = {fila, alVincular};
        productoBuscar.placeholder = 'Selecciona un producto existente para la fila de la factura';
        productoBuscar.value = datos.sku_detectado || datos.nombre_detectado;
        productoBuscar.focus();
        productoBuscar.select();
    }

    let crearProductoOCR;
    if (modalRapido) {
        const formRapido = document.getElementById('productoRapidoForm');
        const erroresRapido = document.getElementById('productoRapidoErrores');
        const guardarRapido = formRapido.querySelector('button[type="submit"]');
        const modal = new bootstrap.Modal(modalRapido);
        let productoNuevo = null;
        let destinoOCR = null;
        const bloqueCosto = document.getElementById('facturaOCRCostoRapido');
        const costoOCR = document.getElementById('facturaOCRCostoProducto');

        abrirProductoRapido.addEventListener('click', () => modal.show());
        if (bloqueCosto) crearProductoOCR = (fila, datos, alCrear) => {
            destinoOCR = {fila, alCrear};
            formRapido.elements.nombre.value = datos.nombre_detectado.slice(0, formRapido.elements.nombre.maxLength);
            formRapido.elements.codigo.value = datos.sku_detectado.slice(0, formRapido.elements.codigo.maxLength);
            formRapido.elements.precio_venta.value = '0';
            costoOCR.value = fila.querySelector('.costo').value;
            costoOCR.disabled = false;
            costoOCR.required = true;
            bloqueCosto.hidden = false;
            modal.show(fila.querySelector('.ocr-crear'));
        };
        modalRapido.addEventListener('shown.bs.modal', () => formRapido.elements.nombre.focus());
        modalRapido.addEventListener('hide.bs.modal', e => {
            if (guardarRapido.disabled) e.preventDefault();
        });
        modalRapido.addEventListener('hidden.bs.modal', () => {
            erroresRapido.hidden = true;
            if (destinoOCR) {
                const {fila, alCrear} = destinoOCR;
                if (productoNuevo) {
                    const producto = productoNuevo;
                    productoNuevo = null;
                    fila.querySelector('.costo').value = costoOCR.value;
                    asignarProductoOCR(fila, producto);
                    alCrear(producto);
                } else {
                    fila.querySelector('.ocr-crear').focus();
                }
                destinoOCR = null;
                formRapido.reset();
                costoOCR.disabled = true;
                bloqueCosto.hidden = true;
                return;
            }
            if (!productoNuevo) {
                abrirProductoRapido.focus();
                return;
            }
            productoBuscar.value = productoNuevo.codigo;
            ++versionProductos;
            productosAbiertos = true;
            productoResultados.replaceChildren(crearResultadoProducto(productoNuevo));
            productoResultados.style.display = 'block';
            productoBuscar.focus();
            productoNuevo = null;
        });

        formRapido.addEventListener('submit', async e => {
            e.preventDefault();
            if (guardarRapido.disabled) return;
            erroresRapido.hidden = true;
            guardarRapido.disabled = true;
            try {
                const respuesta = await fetch(formRapido.action, {
                    method: 'POST',
                    body: new FormData(formRapido),
                });
                const datos = await respuesta.json();
                if (!respuesta.ok) {
                    erroresRapido.textContent = Object.values(datos.errores || {}).flat().join(' ')
                        || 'No se pudo guardar el producto.';
                    erroresRapido.hidden = false;
                    return;
                }
                if (!datos.producto) throw new Error();
                productoNuevo = datos.producto;
                if (!destinoOCR) formRapido.reset();
            } catch {
                erroresRapido.textContent = 'No se pudo guardar el producto.';
                erroresRapido.hidden = false;
            } finally {
                guardarRapido.disabled = false;
            }
            if (productoNuevo) modal.hide();
        });
    }

    selectorIva?.addEventListener('change', recalcularTotales);
    document.getElementById('id_descuento_porcentaje').addEventListener('input', recalcularTotales);
    document.getElementById('id_iva_porcentaje').addEventListener('input', recalcularTotales);

    // ================= Atajos de teclado =================
    function ejecutarAtajo(nombre) {
        if (nombre === 'producto') { productoBuscar && productoBuscar.focus(); }
        else if (nombre === 'proveedor') { proveedorBuscar && proveedorBuscar.focus(); }
    }

    document.querySelectorAll('[data-atajo]').forEach(btn => {
        btn.addEventListener('click', () => ejecutarAtajo(btn.dataset.atajo));
    });

    document.addEventListener('keydown', function (e) {
        if ((modalRapido?.classList.contains('show') || facturaOCR?.modalAbierto()) && ['F2', 'F3', 'F8', 'F9'].includes(e.key)) {
            e.preventDefault();
            return;
        }
        if (e.key === 'F2') { e.preventDefault(); ejecutarAtajo('producto'); }
        else if (e.key === 'F3') { e.preventDefault(); ejecutarAtajo('proveedor'); }
        else if (e.key === 'F8') {
            e.preventDefault();
            form.requestSubmit
                ? form.requestSubmit(document.querySelector('button[name="accion"][value="borrador"]'))
                : form.submit();
        } else if (e.key === 'F9') {
            e.preventDefault();
            form.requestSubmit
                ? form.requestSubmit(document.querySelector('button[name="accion"][value="confirmar"]'))
                : form.submit();
        }
    });

    // ================= Hidratar datos existentes (modo edición) =================
    function hidratarFila(itemGuardado) {
        const clon = filaTemplate.content.cloneNode(true);
        const fila = clon.querySelector('tr');
        if (itemGuardado.id) {
            informarProducto(fila, itemGuardado);
            fila.querySelector('.prod-id').value = itemGuardado.id;
        } else {
            fila.querySelector('.nombre-prod').textContent = itemGuardado.nombre_detectado;
            const editar = fila.querySelector('.editar-prod');
            if (editar) editar.hidden = true;
        }
        fila.querySelector('.cantidad').value = itemGuardado.cantidad;
        fila.querySelector('.costo').value = itemGuardado.costo_unitario;
        fila.querySelector('.descuento').value = itemGuardado.descuento;
        vincularImpuestos(fila, itemGuardado);
        const destino = fila.querySelector('.destino-item');
        if (destino) {
            destino.value = itemGuardado.es_activo_fijo ? '1' : itemGuardado.es_gasto ? '2' : '0';
            const panel = fila.querySelector('.datos-activo');
            panel.hidden = destino.value !== '1';
            for (const campo of panel.querySelectorAll('[name]')) campo.value = itemGuardado[campo.name] || '';
        }
        const img = fila.querySelector('.erp-cart-item-img');
        if (img && itemGuardado.imagen) { img.src = itemGuardado.imagen; }

        const qtyInput = fila.querySelector('.cantidad');
        if (itemGuardado.id) cantidadesInventario.configurar(qtyInput, itemGuardado.unidad_medida);
        else Object.assign(qtyInput, {min: '0.001', step: '0.001'});
        fila.querySelector('.qty-dec').addEventListener('click', () => {
            cantidadesInventario.mover(qtyInput, -1);
            qtyInput.dispatchEvent(new Event('input', {bubbles: true}));
        });
        fila.querySelector('.qty-inc').addEventListener('click', () => {
            cantidadesInventario.mover(qtyInput, 1);
            qtyInput.dispatchEvent(new Event('input', {bubbles: true}));
        });
        qtyInput.addEventListener('input', () => { recalcularFila(fila); recalcularTotales(); });
        fila.querySelector('.costo').addEventListener('input', () => { recalcularFila(fila); recalcularTotales(); });
        fila.querySelector('.descuento').addEventListener('input', () => { recalcularFila(fila); recalcularTotales(); });
        fila.querySelector('.quitar').addEventListener('click', () => { fila.remove(); toggleVacia(); recalcularTotales(); });

        if (itemGuardado.ocr_indice != null) facturaOCR?.prepararFila(fila, itemGuardado);
        itemsBody.appendChild(fila);
        recalcularFila(fila);
    }

    facturaOCR = window.iniciarFacturaOCR?.({
        form, itemsBody, seleccionarProveedor, hidratarFila, recalcularTotales, selectorIva,
        crearProducto: crearProductoOCR, vincularProducto: vincularProductoOCR,
        mostrarFila: fila => fila.scrollIntoView({block: 'nearest'}),
    });

    const datosInicialesEl = document.getElementById('datosInicialesCompra');
    itemsBody.addEventListener('change', event => {
        if (!event.target.matches('.destino-item')) return;
        event.target.closest('tr').querySelector('.datos-activo').hidden = event.target.value !== '1';
    });
    if (datosInicialesEl) {
        try {
            const datos = JSON.parse(datosInicialesEl.textContent);
            if (datos.proveedor) { seleccionarProveedor(datos.proveedor); }
            if (datos.escaneo) {
                facturaOCR?.activar(datos.escaneo);
                if (!datos.proveedor) proveedorBuscar.value = datos.escaneo.proveedor || datos.escaneo.nit;
            }
            if (Array.isArray(datos.items) && datos.items.length) {
                datos.items.forEach(hidratarFila);
                if (filaVacia) filaVacia.style.display = 'none';
            }
        } catch (e) { /* sin datos iniciales válidos, se ignora */ }
    }

    toggleVacia();
    recalcularTotales();
})();

/*
 * order_form.js
 * Lógica del formulario de orden de servicio técnico.
 * - Buscar repuestos del inventario (descuenta stock al confirmar en el servidor).
 * - Agregar repuestos manuales (sin inventario).
 * - Recalcular costo de repuestos, IVA y total en tiempo real.
 */
(function () {
    'use strict';

    const form = document.getElementById('ordenForm');
    if (!form) return;

    const productosUrl = form.dataset.productosUrl;

    const productoBuscar = document.getElementById('productoBuscar');
    const productoResultados = document.getElementById('productoResultados');
    const partesBody = document.getElementById('partesBody');
    const filaVacia = document.getElementById('filaVacia');
    const filaTemplate = document.getElementById('filaParteTemplate');
    const agregarManual = document.getElementById('agregarManual');

    const manoObraInput = document.getElementById('id_mano_obra');
    const tasaServicio = Number(form.dataset.ivaServicio);
    const ivaManoObra = document.getElementById('id_tipo_iva_mano_obra');

    const estimadoInput = document.getElementById('id_costo_estimado');
    const { importePrecio, vincularPrecio } = window.gltPrecio;
    vincularPrecio(estimadoInput);
    const resEstimado = document.getElementById('resEstimado');
    const filaManoObra = document.getElementById('filaManoObra');
    const precioManoObra = document.getElementById('precioManoObra');
    const totalManoObra = document.getElementById('totalManoObra');
    const etiquetaBaseGravable = document.getElementById('etiquetaBaseGravable');
    const resBaseGravable = document.getElementById('resBaseGravable');
    const resIva = document.getElementById('resIva');
    const resTotal = document.getElementById('resTotal');

    function formatear(valor) {
        const n = parseFloat(valor) || 0;
        return '$ ' + n.toLocaleString('es-CO', { maximumFractionDigits: 2 });
    }

    function debounce(fn, ms) {
        let t;
        return function () {
            const args = arguments;
            clearTimeout(t);
            t = setTimeout(() => fn.apply(this, args), ms);
        };
    }


    // ============ Buscar / seleccionar cliente ============
    const clientesUrl = form.dataset.clientesUrl;
    const clientesModalUrl = form.dataset.clientesModalUrl;
    const clienteBuscar = document.getElementById('clienteBuscar');
    const clienteResultados = document.getElementById('clienteResultados');
    const clienteSelect = document.getElementById('id_cliente');
    const clienteSeleccionado = document.getElementById('clienteSeleccionado');
    const clienteNombre = document.getElementById('clienteNombre');
    const clienteLimpiar = document.getElementById('clienteLimpiar');

    function seleccionarCliente(c) {
        if (!clienteSelect) return;
        let option = Array.from(clienteSelect.options).find(o => o.value === String(c.id));
        if (!option) {
            option = new Option((c.nombre || '') + ' (' + (c.documento || '') + ')', String(c.id));
            clienteSelect.add(option);
        }
        clienteSelect.value = String(c.id);
        if (clienteNombre) {
            clienteNombre.textContent = (c.nombre || '') + (c.documento ? ' (' + c.documento + ')' : '');
        }
        if (clienteSeleccionado) clienteSeleccionado.classList.remove('d-none');
        if (clienteBuscar) {
            clienteBuscar.classList.add('d-none');
            clienteBuscar.value = '';
        }
        if (clienteResultados) clienteResultados.style.display = 'none';
    }

    function renderListaClientes(lista) {
        if (!clienteResultados) return;
        clienteResultados.innerHTML = '';
        if (!lista.length) {
            clienteResultados.innerHTML = '<span class="list-group-item text-muted">Sin resultados — usa + para crear cliente</span>';
        } else {
            lista.forEach(c => {
                const item = document.createElement('button');
                item.type = 'button';
                item.className = 'list-group-item list-group-item-action';
                const nombre = document.createElement('strong');
                nombre.textContent = c.nombre || '';
                const datos = document.createElement('small');
                datos.className = 'text-muted';
                datos.textContent = [c.documento, c.telefono].filter(Boolean).join(' · ');
                item.append(nombre, ' ', datos);
                item.addEventListener('click', () => seleccionarCliente(c));
                clienteResultados.appendChild(item);
            });
        }
        clienteResultados.style.display = 'block';
    }

    const buscarClientes = debounce(function () {
        if (!clienteBuscar || !clientesUrl) return;
        const q = clienteBuscar.value.trim();
        fetch(clientesUrl + '?q=' + encodeURIComponent(q))
            .then(r => {
                if (!r.ok) throw new Error('HTTP ' + r.status);
                return r.json();
            })
            .then(data => {
                const lista = (data && data.resultados) ? data.resultados : [];
                renderListaClientes(lista);
            })
            .catch(() => {
                if (clienteResultados) {
                    clienteResultados.innerHTML = '<span class="list-group-item text-danger">No se pudo buscar clientes (permiso o red).</span>';
                    clienteResultados.style.display = 'block';
                }
            });
    }, 250);

    if (clienteBuscar) {
        clienteBuscar.addEventListener('input', buscarClientes);
        // Al enfocar, muestra clientes aunque el campo esté vacío
        clienteBuscar.addEventListener('focus', function () {
            buscarClientes();
        });
    }
    if (clienteLimpiar) {
        clienteLimpiar.addEventListener('click', function () {
            if (clienteSelect) clienteSelect.value = '';
            if (clienteSeleccionado) clienteSeleccionado.classList.add('d-none');
            if (clienteBuscar) {
                clienteBuscar.classList.remove('d-none');
                clienteBuscar.value = '';
                clienteBuscar.focus();
            }
        });
    }
    // Si el formulario vuelve con un cliente ya elegido (errores de validación)
    if (clienteSelect && clienteSelect.value) {
        const opt = clienteSelect.options[clienteSelect.selectedIndex];
        if (opt && opt.value) {
            seleccionarCliente({
                id: opt.value,
                nombre: (opt.textContent || '').replace(/\s*\([^)]*\)\s*$/, '').trim(),
                documento: ((opt.textContent || '').match(/\(([^)]*)\)\s*$/) || [,''])[1],
            });
        }
    }
    document.addEventListener('click', function (e) {
        if (clienteResultados && clienteBuscar &&
            !clienteResultados.contains(e.target) && e.target !== clienteBuscar) {
            clienteResultados.style.display = 'none';
        }
    });

    // ============ Modal: Nuevo cliente ============
    const modalClienteEl = document.getElementById('modalNuevoCliente');
    const modalCliente = modalClienteEl && window.bootstrap
        ? bootstrap.Modal.getOrCreateInstance(modalClienteEl) : null;
    const modalClienteBuscar = document.getElementById('modalClienteBuscar');
    const modalClienteTabla = document.getElementById('modalClienteTabla');
    const formNuevoCliente = document.getElementById('formNuevoCliente');
    const modalClienteErrores = document.getElementById('modalClienteErrores');
    let modalBusquedaSeq = 0, modalBusquedaController = null, clienteCreando = false;

    function renderFilaVaciaModal(mensaje) {
        if (!modalClienteTabla) return;
        modalClienteTabla.innerHTML = '<tr><td colspan="6" class="text-center text-muted py-3">' + mensaje + '</td></tr>';
    }

    const buscarClientesModal = debounce(function () {
        if (!modalClienteEl || !modalClienteEl.classList.contains('show') || !clientesModalUrl) return;
        const seq = ++modalBusquedaSeq;
        if (modalBusquedaController) modalBusquedaController.abort();
        modalBusquedaController = new AbortController();
        const q = modalClienteBuscar ? modalClienteBuscar.value.trim() : '';
        fetch(clientesModalUrl + '?q=' + encodeURIComponent(q), { signal: modalBusquedaController.signal })
            .then(r => { if (!r.ok) throw new Error('error'); return r.json(); })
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
                    [c.documento, c.nombre, c.tipo_persona, c.telefono || '—', c.ciudad || '—'].forEach(value => {
                        const td = document.createElement('td');
                        td.textContent = value || '';
                        fila.appendChild(td);
                    });
                    const action = document.createElement('td');
                    const button = document.createElement('button');
                    button.type = 'button';
                    button.className = 'btn btn-sm btn-outline-primary';
                    button.textContent = 'Elegir';
                    button.addEventListener('click', function () {
                        seleccionarCliente(c);
                        modalCliente && modalCliente.hide();
                    });
                    action.appendChild(button);
                    fila.appendChild(action);
                    modalClienteTabla.appendChild(fila);
                });
            })
            .catch(err => {
                if (err.name !== 'AbortError' && seq === modalBusquedaSeq) {
                    renderFilaVaciaModal('No se pudo buscar clientes. Reintenta.');
                }
            });
    }, 250);

    if (modalClienteBuscar) {
        modalClienteBuscar.addEventListener('input', buscarClientesModal);
    }
    if (modalClienteEl) {
        modalClienteEl.addEventListener('shown.bs.modal', function () {
            if (modalClienteErrores) modalClienteErrores.textContent = '';
            if (modalClienteBuscar) {
                modalClienteBuscar.value = '';
                modalClienteBuscar.focus();
            }
            renderFilaVaciaModal('Escribe para buscar…');
        });
        modalClienteEl.addEventListener('hide.bs.modal', function (e) {
            if (clienteCreando) e.preventDefault();
        });
        modalClienteEl.addEventListener('hidden.bs.modal', function () {
            if (formNuevoCliente) formNuevoCliente.reset();
            if (modalClienteErrores) modalClienteErrores.textContent = '';
            if (typeof actualizarDigitoVerificacionModal === 'function') actualizarDigitoVerificacionModal();
        });
    }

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
            if (!window.ClientesModal) {
                if (modalClienteErrores) modalClienteErrores.textContent = 'Falta clients_modal.js';
                return;
            }
            clienteCreando = true;
            const submit = formNuevoCliente.querySelector('[type=submit]');
            if (submit) submit.disabled = true;
            const liberar = function () {
                clienteCreando = false;
                if (submit) submit.disabled = false;
            };
            if (modalClienteErrores) modalClienteErrores.innerHTML = '';
            window.ClientesModal.enviarClienteAjax({
                form: formNuevoCliente,
                url: formNuevoCliente.dataset.crearUrl,
                onSuccess: function (cliente) {
                    liberar();
                    seleccionarCliente(cliente);
                    formNuevoCliente.reset();
                    actualizarDigitoVerificacionModal();
                    modalCliente && modalCliente.hide();
                },
                onError: function (errores) {
                    liberar();
                    const mensajes = [];
                    Object.values(errores || {}).forEach(function (lista) {
                        (lista || []).forEach(function (m) { mensajes.push(m); });
                    });
                    if (modalClienteErrores) {
                        modalClienteErrores.textContent = mensajes.length
                            ? mensajes.join(' ')
                            : 'No se pudo crear el cliente. Revisa los datos.';
                    }
                },
                onNetworkError: function () {
                    liberar();
                    if (modalClienteErrores) {
                        modalClienteErrores.textContent = 'No se pudo conectar con el servidor. Intenta de nuevo.';
                    }
                },
            });
        });
    }

    // Catálogo POS: usa la búsqueda paginada del inventario de la empresa.
    const estadoProductos = document.getElementById('productosEstado');
    const anterior = document.getElementById('productosAnterior');
    const siguiente = document.getElementById('productosSiguiente');
    let pagina = 1;
    let peticion = null;

    async function cargarProductos() {
        if (peticion) peticion.abort();
        const controller = new AbortController();
        peticion = controller;
        const query = new URLSearchParams({ q: productoBuscar.value.trim(), page: pagina, por_pagina: 12 });
        anterior.disabled = siguiente.disabled = true;
        estadoProductos.textContent = 'Cargando productos…';
        try {
            const respuesta = await fetch(productosUrl + '?' + query, { signal: controller.signal });
            if (!respuesta.ok) throw new Error('Catálogo no disponible');
            const { resultados, paginacion } = await respuesta.json();
            if (peticion !== controller) return;
            productoResultados.replaceChildren();
            resultados.forEach(producto => {
                const boton = document.createElement('button');
                boton.type = 'button';
                boton.className = 'repair-product';
                boton.disabled = Number(producto.stock) < 1;
                const visual = document.createElement('span');
                visual.className = 'repair-product-visual';
                if (producto.imagen) {
                    const imagen = document.createElement('img');
                    imagen.src = producto.imagen;
                    imagen.alt = '';
                    imagen.loading = 'lazy';
                    visual.append(imagen);
                } else {
                    const icono = document.createElement('i');
                    icono.className = 'bi bi-box-seam';
                    icono.setAttribute('aria-hidden', 'true');
                    visual.append(icono);
                }
                const nombre = document.createElement('strong');
                nombre.textContent = producto.nombre;
                const stock = document.createElement('small');
                stock.textContent = boton.disabled ? 'Sin unidades disponibles' : 'Stock: ' + producto.stock;
                const precio = document.createElement('span');
                precio.className = 'repair-product-price';
                precio.textContent = formatear(producto.precio_venta);
                boton.append(visual, nombre, stock, precio);
                boton.addEventListener('click', () => agregarParte(producto));
                productoResultados.append(boton);
            });
            estadoProductos.textContent = paginacion.total
                ? paginacion.total + ' productos · Página ' + pagina + ' de ' + paginacion.paginas
                : 'No encontramos productos.';
            anterior.disabled = pagina <= 1;
            siguiente.disabled = pagina >= paginacion.paginas;
        } catch (error) {
            if (error.name === 'AbortError') return;
            productoResultados.replaceChildren();
            estadoProductos.textContent = 'No se pudo cargar el inventario. Usa el buscador para reintentar.';
        }
    }
    const buscarProductos = debounce(cargarProductos, 220);
    productoBuscar.addEventListener('input', () => {
        if (peticion) peticion.abort();
        pagina = 1;
        buscarProductos();
    });
    productoBuscar.addEventListener('keydown', e => {
        if (e.key === 'Enter') e.preventDefault();
    });
    anterior.addEventListener('click', () => { pagina -= 1; cargarProductos(); });
    siguiente.addEventListener('click', () => { pagina += 1; cargarProductos(); });
    cargarProductos();

    function crearFila() {
        const clon = filaTemplate.content.cloneNode(true);
        const fila = clon.querySelector('tr');
        fila.querySelector('.cantidad').addEventListener('input', () => { validarStock(fila); recalcularFila(fila); recalcularTotales(); });
        fila.querySelector('.precio').addEventListener('input', () => { recalcularFila(fila); recalcularTotales(); });
        fila.querySelector('.quitar').addEventListener('click', () => { fila.remove(); recalcularTotales(); });
        partesBody.appendChild(fila);
        return fila;
    }

    function agregarParte(p) {
        const existente = partesBody.querySelector('.parte-fila .prod-id[value="' + p.id + '"]');
        if (existente) {
            const fila = existente.closest('tr');
            fila.dataset.stock = p.stock;
            const cant = fila.querySelector('.cantidad');
            cant.value = parseInt(cant.value || '0', 10) + 1;
            validarStock(fila);
            recalcularFila(fila);
            recalcularTotales();
        } else {
            const fila = crearFila();
            fila.querySelector('.descripcion').value = p.nombre;
            fila.querySelector('.prod-id').value = p.id;
            fila.querySelector('.precio').value = p.precio_venta;
            fila.querySelector('.info-stock').textContent = p.codigo + ' · Stock: ' + p.stock;
            fila.dataset.stock = p.stock;
            fila.dataset.iva = p.iva_porcentaje;
            recalcularFila(fila);
            recalcularTotales();
        }
        estadoProductos.textContent = p.nombre + ' añadido a la orden.';
    }

    if (agregarManual) {
        agregarManual.addEventListener('click', () => {
            const fila = crearFila();
            fila.dataset.stock = '999999';
            fila.querySelector('.descripcion').focus();
            recalcularTotales();
        });
    }

    function validarStock(fila) {
        const stock = parseInt(fila.dataset.stock || '999999', 10);
        const cantInput = fila.querySelector('.cantidad');
        let cant = parseInt(cantInput.value || '0', 10);
        if (cant > stock) {
            cantInput.value = stock;
            cantInput.classList.add('is-invalid');
            setTimeout(() => cantInput.classList.remove('is-invalid'), 1200);
        }
    }

    function recalcularFila(fila) {
        const cant = parseFloat(fila.querySelector('.cantidad').value) || 0;
        const precio = parseFloat(fila.querySelector('.precio').value) || 0;
        const subtotal = cant * precio;
        fila.querySelector('.subtotal-celda').textContent = formatear(subtotal);
    }

    function ivaIncluidoCentavos(total, porcentaje) {
        const base = total / (1 + porcentaje / 100);
        // Redondeo a pares, como el Decimal usado por la factura.
        const piso = Math.floor(base);
        const redondeado = Math.abs(base - piso - .5) < 1e-9 ? piso + (piso % 2) : Math.round(base);
        return total - redondeado;
    }

    function recalcularTotales() {
        const manoObra = Math.round((parseFloat(manoObraInput.value) || 0) * 100);
        let total = manoObra;
        let importeGravado = ivaManoObra.value === 'gravado' && tasaServicio > 0 ? manoObra : 0;
        let ivaValor = ivaIncluidoCentavos(importeGravado, tasaServicio);
        partesBody.querySelectorAll('.parte-fila').forEach(fila => {
            const cant = parseFloat(fila.querySelector('.cantidad').value) || 0;
            const precio = parseFloat(fila.querySelector('.precio').value) || 0;
            const subtotal = Math.round(cant * precio * 100);
            total += subtotal;
            const tasa = Number(fila.dataset.iva);
            if (tasa > 0) {
                importeGravado += subtotal;
                ivaValor += ivaIncluidoCentavos(subtotal, tasa);
            }
        });

        filaManoObra.hidden = manoObra <= 0;
        precioManoObra.textContent = totalManoObra.textContent = formatear(manoObra / 100);
        filaVacia.hidden = !filaManoObra.hidden || Boolean(partesBody.querySelector('.parte-fila'));
        const estimado = importePrecio(estimadoInput.value);
        resEstimado.textContent = estimado === null ? '—' : formatear(estimado);
        etiquetaBaseGravable.hidden = resBaseGravable.hidden = importeGravado === 0;
        resBaseGravable.textContent = formatear((importeGravado - ivaValor) / 100);
        resIva.textContent = formatear(ivaValor / 100);
        resTotal.textContent = formatear(total / 100);
    }

    manoObraInput.addEventListener('input', recalcularTotales);
    estimadoInput.addEventListener('input', recalcularTotales);
    ivaManoObra.addEventListener('change', recalcularTotales);

    const iniciales = document.getElementById('partes-iniciales');
    if (iniciales) JSON.parse(iniciales.textContent).forEach(parte => {
        const fila = crearFila();
        fila.querySelector('.prod-id').value = parte.id;
        fila.querySelector('.descripcion').value = parte.nombre;
        fila.querySelector('.cantidad').value = parte.cantidad;
        fila.querySelector('.precio').value = parte.precio;
        fila.dataset.iva = parte.iva;
        recalcularFila(fila);
    });

    form.addEventListener('submit', function (e) {
        const cliente = document.getElementById('id_cliente');
        if (cliente && !cliente.value) {
            e.preventDefault();
            clienteBuscar.focus();
            alert('Debes seleccionar un cliente.');
            return;
        }
        const equipoInput = document.getElementById('id_equipo');
        if (equipoInput && !equipoInput.value.trim()) {
            e.preventDefault();
            const modalEl = document.getElementById('modalEquipo');
            if (modalEl && window.bootstrap) {
                bootstrap.Modal.getOrCreateInstance(modalEl).show();
            }
            return;
        }
        form.querySelector('#btnCrearOrden').disabled = true;
    });
    window.addEventListener('pageshow', () => {
        form.querySelector('#btnCrearOrden').disabled = false;
    });

    const modalEquipo = document.getElementById('modalEquipo');
    const diagnostico = document.getElementById('id_diagnostico');
    modalEquipo.addEventListener('shown.bs.modal', evento => {
        const campo = evento.relatedTarget?.id === 'btnDiagnosticoInicial'
            ? diagnostico : modalEquipo.querySelector(':invalid') || document.getElementById('id_equipo');
        campo.focus();
    });
    form.addEventListener('invalid', evento => {
        const detalles = evento.target.closest('details');
        if (detalles) detalles.open = true;
        if (modalEquipo.contains(evento.target) && !modalEquipo.classList.contains('show')) {
            evento.preventDefault();
            bootstrap.Modal.getOrCreateInstance(modalEquipo).show();
        }
    }, true);
    modalEquipo.addEventListener('input', evento => {
        const campo = evento.target;
        if (!campo.matches('input[type="text"], textarea')) return;
        const inicio = campo.selectionStart;
        const fin = campo.selectionEnd;
        const valor = campo.value;
        campo.value = valor.toUpperCase();
        campo.setSelectionRange(valor.slice(0, inicio).toUpperCase().length, valor.slice(0, fin).toUpperCase().length);
    });
    document.querySelectorAll('.erp-checklist-item input[type="checkbox"]').forEach(chk => {
        const item = chk.closest('.erp-checklist-item');
        const sync = () => item.classList.toggle('is-checked', chk.checked);
        chk.addEventListener('change', sync);
        sync();
    });

    // ================= Fotos del equipo =================
    (function initFotosEquipo() {
        const btnTomarFoto = document.getElementById('btnTomarFoto');
        const btnAdjuntarFoto = document.getElementById('btnAdjuntarFoto');
        const inputTomarFoto = document.getElementById('inputTomarFoto');
        const inputAdjuntarFoto = document.getElementById('inputAdjuntarFoto');
        const inputFotosReal = document.getElementById('inputFotosReal');
        const fotosPreview = document.getElementById('fotosPreview');
        if (!inputFotosReal) return;

        let archivos = [];

        function sincronizarInputReal() {
            const dt = new DataTransfer();
            archivos.forEach(f => dt.items.add(f));
            inputFotosReal.files = dt.files;
        }

        function renderPreview() {
            fotosPreview.innerHTML = '';
            archivos.forEach((archivo, idx) => {
                const url = URL.createObjectURL(archivo);
                const thumb = document.createElement('div');
                thumb.className = 'erp-foto-thumb';
                thumb.innerHTML = '<img src="' + url + '" alt="Foto del equipo">' +
                    '<button type="button" class="erp-foto-quitar" title="Quitar"><i class="bi bi-x"></i></button>';
                thumb.querySelector('.erp-foto-quitar').addEventListener('click', () => {
                    archivos.splice(idx, 1);
                    sincronizarInputReal();
                    renderPreview();
                });
                fotosPreview.appendChild(thumb);
            });
        }

        function agregarArchivos(fileList) {
            Array.from(fileList || []).forEach(f => archivos.push(f));
            sincronizarInputReal();
            renderPreview();
        }

        if (btnTomarFoto && inputTomarFoto) {
            btnTomarFoto.addEventListener('click', () => inputTomarFoto.click());
            inputTomarFoto.addEventListener('change', () => {
                agregarArchivos(inputTomarFoto.files);
                inputTomarFoto.value = '';
            });
        }
        if (btnAdjuntarFoto && inputAdjuntarFoto) {
            btnAdjuntarFoto.addEventListener('click', () => inputAdjuntarFoto.click());
            inputAdjuntarFoto.addEventListener('change', () => {
                agregarArchivos(inputAdjuntarFoto.files);
                inputAdjuntarFoto.value = '';
            });
        }
    })();

    const marcaEquipo = document.getElementById('id_marca');
    const modeloEquipo = document.getElementById('id_modelo_equipo');
    const tipoEquipo = document.getElementById('id_equipo');
    const referencias = Array.from(document.querySelectorAll('[data-referencia]'));
    let solicitudReferencia;

    referencias.forEach(figura => {
        figura.querySelector('img').addEventListener('error', () => { figura.hidden = true; });
    });

    const buscarReferencia = debounce(async () => {
        const marca = marcaEquipo.value.trim();
        const modelo = modeloEquipo.value.trim();
        if (tipoEquipo.value !== 'CELULAR' || !marca || !modelo) return;
        const controlador = new AbortController();
        solicitudReferencia = controlador;
        const query = new URLSearchParams({ marca, modelo });
        try {
            const respuesta = await fetch(form.dataset.referenciaUrl + '?' + query, { signal: controlador.signal });
            if (!respuesta.ok) return;
            const { imagen } = await respuesta.json();
            if (!imagen || controlador.signal.aborted) return;
            referencias.forEach(figura => {
                figura.hidden = false;
                figura.querySelector('img').src = imagen;
            });
        } catch {
            // La foto es auxiliar. El alta sigue disponible sin coincidencia ni conexión.
        }
    }, 300);

    function actualizarReferencia() {
        if (solicitudReferencia) solicitudReferencia.abort();
        referencias.forEach(figura => { figura.hidden = true; });
        buscarReferencia();
    }

    marcaEquipo.addEventListener('input', actualizarReferencia);
    modeloEquipo.addEventListener('input', actualizarReferencia);
    tipoEquipo.addEventListener('change', actualizarReferencia);
    actualizarReferencia();

    function actualizarResumenEquipo() {
        const tipo = tipoEquipo.value;
        if (!tipo) return;
        const nombre = [marcaEquipo.value.trim(), modeloEquipo.value.trim()].filter(Boolean).join(' ');
        const imei = [document.getElementById('id_imei').value.trim(), document.getElementById('id_imei2').value.trim()]
            .filter(Boolean).join(' / ');
        document.getElementById('resEquipoTitulo').textContent = nombre || tipo;
        document.getElementById('resEquipoDatos').textContent = [nombre && tipo, imei && 'IMEI: ' + imei]
            .filter(Boolean).join(' · ');
        document.getElementById('equipoVacio').classList.add('d-none');
        document.getElementById('equipoResumen').classList.remove('d-none');
    }

    const btnGuardarEquipo = document.getElementById('btnGuardarEquipo');
    if (btnGuardarEquipo) {
        btnGuardarEquipo.addEventListener('click', () => {
            for (const campo of modalEquipo.querySelectorAll('input, select, textarea')) {
                if (!campo.checkValidity()) {
                    const detalles = campo.closest('details');
                    if (detalles) detalles.open = true;
                    campo.reportValidity();
                    return;
                }
            }
            actualizarResumenEquipo();
            const modalEl = document.getElementById('modalEquipo');
            if (modalEl && window.bootstrap) {
                bootstrap.Modal.getOrCreateInstance(modalEl).hide();
            }
        });
    }
    // Si la orden se reabre con errores de validación del servidor y el
    // equipo ya tenía datos, muestra la tarjeta resumen directamente.
    actualizarResumenEquipo();

    // ================= Atajos de teclado =================
    document.addEventListener('keydown', function (e) {
        const modalAbierto = document.querySelector('.modal.show');
        if (e.key === 'F2') {
            e.preventDefault();
            if (!modalAbierto) productoBuscar.focus();
        } else if (e.key === 'F9') {
            e.preventDefault();
            if (modalAbierto && modalAbierto.id === 'modalEquipo') {
                btnGuardarEquipo && btnGuardarEquipo.click();
            } else if (!modalAbierto) {
                form.requestSubmit();
            }
        }
        // Esc ya cierra el modal (comportamiento nativo de Bootstrap).
    });

    recalcularTotales();
})();

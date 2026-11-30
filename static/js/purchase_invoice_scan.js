/* Flujo de escaneo y revisión de facturas de compra. */
window.iniciarFacturaOCR = function ({form, itemsBody, seleccionarProveedor, hidratarFila, recalcularTotales,
    crearProducto, vincularProducto, mostrarFila, selectorIva}) {
    const el = id => document.getElementById('facturaOCR' + id);
    const modalEl = el('Modal');
    if (!modalEl) return null;

    document.body.append(modalEl);
    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    const proveedorModal = document.getElementById('modalNuevoProveedor');
    const adjunto = el('Adjunto');
    const archivoInput = el('Archivo');
    const captura = el('Captura');
    const progreso = el('Progreso');
    const estado = el('Estado');
    const error = el('Error');
    const barra = el('Barra');
    const zona = el('Zona');
    const filas = () => [...itemsBody.querySelectorAll('.item-fila')];
    const importe = valor => '$ ' + Number(valor).toLocaleString('es-CO', {maximumFractionDigits: 2});
    let escaneo = null;
    let pagina = 0;
    let ocupado = false;
    let vistaUrl;
    let modoConIva = selectorIva.value === '1';

    function paginar() {
        if (!escaneo) return;
        const todas = filas();
        const paginas = Math.max(1, Math.ceil(todas.length / 20));
        pagina = Math.min(pagina, paginas - 1);
        todas.forEach((fila, i) => { fila.hidden = Math.floor(i / 20) !== pagina; });
        const nav = el('Paginacion');
        nav.hidden = paginas === 1;
        nav.querySelector('span').textContent = `${pagina + 1} de ${paginas}`;
        nav.querySelector('[data-pagina="-1"]').disabled = pagina === 0;
        nav.querySelector('[data-pagina="1"]').disabled = pagina >= paginas - 1;
        const pendientes = todas.filter(fila => fila.dataset.ocr !== undefined &&
            (!fila.querySelector('.prod-id').value || !fila.querySelector('.ocr-verificado').checked)).length;
        el('Pendientes').textContent = pendientes ? `Pendientes: ${pendientes}.` : 'Todas las filas verificadas.';
        if (!pendientes) el('Validacion').hidden = true;
    }

    function irAFila(fila) {
        if (!fila || !fila.isConnected) return;
        pagina = Math.floor(filas().indexOf(fila) / 20);
        paginar();
        mostrarFila(fila);
    }

    el('Paginacion').addEventListener('click', event => {
        const boton = event.target.closest('[data-pagina]');
        if (!boton) return;
        pagina += Number(boton.dataset.pagina);
        paginar();
    });

    function actualizarTotal(total) {
        if (!escaneo) return;
        const valores = [['Total factura', escaneo.total], ['IVA detectado', escaneo.iva],
            ['Retención detectada', escaneo.retencion]];
        const texto = valores.filter(([, valor]) => valor != null).map(([etiqueta, valor]) => etiqueta + ' ' + importe(valor));
        el('Totales').textContent = texto.join(' · ');
        el('Totales').hidden = !texto.length;
        const diferencia = Math.abs(Math.round(total * 100) - Math.round(escaneo.total * 100));
        el('Diferencia').hidden = escaneo.total == null ||
            !(diferencia > 100000 || diferencia > Math.round(escaneo.total * 100) / 100);
    }

    function activar(datos) {
        escaneo = datos;
        el('Id').value = datos.id;
        el('Revision').hidden = false;
        adjunto.querySelector('span').textContent = datos.archivo;
        adjunto.hidden = false;
        if (el('Subir')) el('Subir').hidden = true;
        actualizarProveedor();
    }

    function actualizarProveedor() {
        const seleccionado = form.elements.proveedor.value;
        el('ProveedorNuevo').hidden = !escaneo || !!seleccionado || !(escaneo.proveedor || escaneo.nit);
    }

    document.getElementById('proveedorLimpiar').addEventListener('click', actualizarProveedor);
    form.elements.proveedor.addEventListener('change', actualizarProveedor);
    el('ProveedorNuevo').addEventListener('click', () => {
        const campos = document.getElementById('formNuevoProveedor').elements;
        campos.razon_social.value = escaneo.proveedor;
        campos.nit.value = escaneo.nit.replace(/[.\s]/g, '').slice(0, 30);
        bootstrap.Modal.getOrCreateInstance(proveedorModal).show(el('ProveedorNuevo'));
    });
    window.ProveedoresModal.init({
        onSuccess: proveedor => seleccionarProveedor({...proveedor, documento: proveedor.nit}),
    });

    function prepararFila(fila, datos) {
        fila.dataset.ocr = datos.ocr_indice;
        const verificado = fila.querySelector('.ocr-verificado');
        fila.querySelector('[name="ocr_indice"]').value = datos.ocr_indice;
        fila.querySelector('.ocr-fila').hidden = false;
        const indicador = fila.querySelector('.ocr-confianza');
        const confianza = datos.confianza_ocr;
        const color = confianza > 90 ? 'success' : confianza >= 70 ? 'warning' : 'danger';
        indicador.classList.add('text-bg-' + color);
        indicador.textContent = `${confianza}% OCR${confianza < 70 ? ' · Revisar' : ''}`;
        fila.querySelector('.ocr-nombre').textContent = datos.nombre && datos.nombre !== datos.nombre_detectado
            ? 'Detectado: ' + datos.nombre_detectado : '';
        verificado.value = datos.ocr_indice;
        verificado.checked = datos.ocr_verificado;
        verificado.disabled = !datos.id;
        fila.querySelector('.ocr-producto-nuevo').hidden = Boolean(datos.id);
        const crear = fila.querySelector('.ocr-crear');
        const vincular = fila.querySelector('.ocr-vincular');
        crear.hidden = Boolean(datos.id);
        vincular.hidden = Boolean(datos.id);
        fila.querySelector('.quitar').hidden = true;
        fila.classList.toggle('table-warning', !datos.id);

        fila.addEventListener('input', event => {
            if (!event.target.matches('.ocr-verificado')) verificado.checked = false;
            paginar();
        });
        fila.addEventListener('change', event => {
            if (!event.target.matches('.ocr-verificado')) verificado.checked = false;
            paginar();
        });
        fila.querySelector('.ocr-editar').addEventListener('click', () => fila.querySelector('.cantidad').focus());
        const asociar = producto => {
            verificado.disabled = false;
            fila.querySelector('.ocr-producto-nuevo').hidden = true;
            crear.hidden = true;
            vincular.hidden = true;
            fila.querySelector('.ocr-nombre').textContent = producto.nombre === datos.nombre_detectado
                ? '' : 'Detectado: ' + datos.nombre_detectado;
            fila.classList.remove('table-warning');
            paginar();
            irAFila(fila);
            verificado.focus();
        };
        crear.addEventListener('click', () => crearProducto(fila, datos, asociar));
        vincular.addEventListener('click', () => vincularProducto(fila, datos, asociar));
    }

    function cargarExtraccion(datos) {
        activar({...datos, id: datos.escaneo_id});
        const buscarProveedor = document.getElementById('proveedorBuscar');
        if (datos.proveedor_existente) seleccionarProveedor(datos.proveedor_existente);
        else {
            document.getElementById('proveedorLimpiar').click();
            buscarProveedor.value = datos.proveedor || datos.nit;
        }
        if (datos.numero_factura) form.elements.numero_factura_proveedor.value = datos.numero_factura;
        if (datos.fecha) form.elements.fecha_documento.value = datos.fecha;
        form.elements.observaciones.value = datos.descripcion ||
            ['Factura', datos.numero_factura, datos.proveedor].filter(Boolean).join(' ');
        const costoIncluyeIva = selectorIva.value === '1';
        datos.productos.forEach((linea, indice) => {
            const tasa = linea.iva_porcentaje ?? (datos.iva === 0 ? 0 : linea.producto?.iva_compra);
            const tasaAplicada = tasa === '' || tasa == null ? Number(form.elements.iva_porcentaje.value) : Number(tasa);
            const factor = 1 + tasaAplicada / 100;
            const redondear = valor => Math.round((valor + Number.EPSILON) * 100) / 100;
            const costo = costoIncluyeIva
                ? linea.costo_unitario ?? (linea.costo_unitario_sin_iva == null ? '' : redondear(linea.costo_unitario_sin_iva * factor))
                : linea.costo_unitario_sin_iva ?? (linea.costo_unitario == null ? '' : redondear(linea.costo_unitario / factor));
            const datosFila = {
                ...linea.producto,
                nombre_detectado: linea.nombre,
                sku_detectado: linea.sku || '',
                cantidad: linea.cantidad ?? '',
                costo_unitario: costo,
                descuento: costoIncluyeIva ? linea.descuento ?? 0 : redondear((linea.descuento ?? 0) / factor),
                iva_compra: tasa ?? '',
                otro_impuesto: 0,
                ocr_indice: indice,
                confianza_ocr: linea.confianza,
                ocr_verificado: false,
            };
            hidratarFila(datosFila);
        });
        recalcularTotales();
    }

    function limpiarVistaPrevia() {
        if (vistaUrl) URL.revokeObjectURL(vistaUrl);
        vistaUrl = null;
        el('Imagen').removeAttribute('src');
        el('Pdf').removeAttribute('src');
        el('PdfEnlace').removeAttribute('href');
        el('Vista').hidden = true;
    }

    function mostrarConfiguracion(mensaje) {
        zona.hidden = true;
        error.textContent = mensaje;
        error.hidden = false;
        el('Configuracion').hidden = false;
        modal.show(el('Subir'));
    }

    function requiereConfiguracion() {
        const estadoIA = form.dataset.facturaOcrEstado;
        if (estadoIA === 'sin_llave' || estadoIA === 'error_cifrado') {
            mostrarConfiguracion(estadoIA === 'sin_llave'
                ? 'Configura OPENAI_API_KEY para escanear facturas'
                : 'No se pudo acceder a la llave de OpenAI. Revisa la configuración.');
            return true;
        }
        return false;
    }

    async function enviarFactura(archivo) {
        const url = form.dataset.facturaOcrUrl;
        const maxParte = 4 * 1024 * 1024;
        const cargaId = archivo.size > maxParte && globalThis.crypto?.randomUUID?.();
        const cuerpoBase = () => {
            const cuerpo = new FormData();
            cuerpo.append('csrfmiddlewaretoken', form.elements.csrfmiddlewaretoken.value);
            cuerpo.append('referencia_compra', form.elements.referencia_compra.value);
            if (cargaId) cuerpo.append('carga_id', cargaId);
            return cuerpo;
        };
        let terminada = false;
        try {
            for (let offset = 0; offset < archivo.size; offset += maxParte) {
                const cuerpo = cuerpoBase();
                const fin = Math.min(offset + maxParte, archivo.size);
                if (cargaId) {
                    cuerpo.append('offset', offset);
                    cuerpo.append('ultima', fin === archivo.size ? '1' : '0');
                    cuerpo.append('archivo', archivo.slice(offset, fin), archivo.name);
                } else {
                    cuerpo.append('archivo', archivo);
                }
                const respuesta = await fetch(url, {method: 'POST', body: cuerpo});
                if (respuesta.status !== 202) {
                    terminada = respuesta.ok;
                    return {respuesta, datos: await respuesta.json()};
                }
            }
            throw new Error('Carga incompleta');
        } finally {
            if (cargaId && !terminada) {
                const cancelar = cuerpoBase();
                cancelar.append('cancelar', '1');
                // Solo descarta una carga que todavía espera partes.
                fetch(url, {method: 'POST', body: cancelar}).catch(() => {});
            }
        }
    }

    async function escanear(archivo) {
        if (!archivo || ocupado || escaneo || form.dataset.facturaOcrEstado === 'desactivado' || requiereConfiguracion()) return;
        limpiarVistaPrevia();
        progreso.hidden = true;
        estado.textContent = '';
        error.hidden = true;
        modal.show(el('Subir'));
        if (!/\.(jpe?g|png|webp|pdf)$/i.test(archivo.name) || !archivo.size || archivo.size > 10 * 1024 * 1024) {
            error.textContent = 'Selecciona una factura JPG, PNG, WEBP o PDF de hasta 10 MB.';
            error.hidden = false;
            return;
        }
        const pdf = /\.pdf$/i.test(archivo.name);
        vistaUrl = URL.createObjectURL(pdf ? new Blob([archivo], {type: 'application/pdf'}) : archivo);
        el('Imagen').hidden = pdf;
        el('Pdf').hidden = !pdf;
        el('PdfEnlace').hidden = !pdf;
        (pdf ? el('Pdf') : el('Imagen')).src = vistaUrl;
        if (pdf) el('PdfEnlace').href = vistaUrl;
        el('Nombre').textContent = archivo.name;
        el('Vista').hidden = false;
        estado.textContent = 'Escaneando factura... Extrayendo productos, costos y cantidades';
        progreso.removeAttribute('value');
        progreso.hidden = false;
        ocupado = true;
        el('Cerrar').disabled = true;
        el('Seleccionar').disabled = true;
        el('Camara').disabled = true;

        try {
            const {respuesta, datos} = await enviarFactura(archivo);
            if (datos.codigo === 'configurar_openai') {
                mostrarConfiguracion(datos.error);
            } else if (!respuesta.ok) {
                error.textContent = datos.error || 'No se pudo escanear la factura.';
                error.hidden = false;
            } else {
                cargarExtraccion(datos);
                progreso.value = 1;
                estado.textContent = `${datos.productos.length} productos detectados`;
                zona.hidden = true;
            }
        } catch {
            error.textContent = 'No se pudo completar el escaneo. Intenta de nuevo.';
            error.hidden = false;
        } finally {
            if (!error.hidden) estado.textContent = '';
            progreso.hidden = !error.hidden;
            ocupado = false;
            el('Cerrar').disabled = false;
            el('Seleccionar').disabled = false;
            el('Camara').disabled = false;
        }
    }

    el('Subir')?.addEventListener('click', () => {
        if (requiereConfiguracion()) return;
        modal.show(el('Subir'));
        archivoInput.click();
    });
    el('Seleccionar').addEventListener('click', () => archivoInput.click());
    el('Camara').addEventListener('click', () => captura.click());
    for (const input of [archivoInput, captura]) {
        input.addEventListener('change', () => {
            escanear(input.files[0]);
            input.value = '';
        });
    }
    for (const blanco of el('Subir') ? [barra, zona].filter(Boolean) : []) {
        blanco.addEventListener('dragover', event => {
            if (!event.dataTransfer.types.includes('Files')) return;
            event.preventDefault();
            event.dataTransfer.dropEffect = ocupado || escaneo ? 'none' : 'copy';
            blanco.classList.add('factura-ocr-arrastrando');
        });
        blanco.addEventListener('dragleave', event => {
            if (!blanco.contains(event.relatedTarget)) blanco.classList.remove('factura-ocr-arrastrando');
        });
        blanco.addEventListener('drop', event => {
            event.preventDefault();
            blanco.classList.remove('factura-ocr-arrastrando');
            escanear(event.dataTransfer.files[0]);
        });
    }
    modalEl.addEventListener('hide.bs.modal', event => { if (ocupado) event.preventDefault(); });
    modalEl.addEventListener('hidden.bs.modal', () => {
        limpiarVistaPrevia();
        if (escaneo) el('Revision').scrollIntoView({block: 'nearest'});
        else el('Subir')?.focus();
    });

    let primerInvalido = null;
    form.addEventListener('invalid', event => {
        if (escaneo && event.target === form.elements.proveedor) {
            event.preventDefault();
            document.getElementById('proveedorBuscar').focus();
            const aviso = el('Validacion');
            aviso.textContent = 'Selecciona o crea el proveedor de la factura.';
            aviso.hidden = false;
            return;
        }
        const fila = event.target.closest('.item-fila');
        if (!escaneo || !fila || primerInvalido) return;
        primerInvalido = fila;
        irAFila(fila);
        queueMicrotask(() => { primerInvalido = null; });
    }, true);
    form.addEventListener('submit', event => {
        if (ocupado) event.preventDefault();
        if (!escaneo || event.submitter?.value === 'borrador') return;
        const pendiente = filas().find(fila => fila.dataset.ocr !== undefined &&
            (!fila.querySelector('.prod-id').value || !fila.querySelector('.ocr-verificado').checked));
        if (!pendiente) return;
        event.preventDefault();
        irAFila(pendiente);
        const aviso = el('Validacion');
        aviso.textContent = 'Verifica todas las filas y crea los productos nuevos antes de confirmar la compra.';
        aviso.hidden = false;
        aviso.focus();
    });
    selectorIva.addEventListener('change', () => {
        const incluyeIva = selectorIva.value === '1';
        if (escaneo && incluyeIva !== modoConIva) {
            filas().filter(fila => fila.dataset.ocr !== undefined).forEach(fila => {
                const tasa = fila.querySelector('.iva-item').value || form.elements.iva_porcentaje.value;
                const otro = fila.querySelector('.otro-impuesto-item').value;
                const factor = 1 + (Number(tasa) + Number(otro)) / 100;
                for (const selector of ['.costo', '.descuento']) {
                    const campo = fila.querySelector(selector);
                    if (campo.value !== '') campo.value = (Number(campo.value) * (incluyeIva ? factor : 1 / factor)).toFixed(2);
                }
                fila.querySelector('.ocr-verificado').checked = false;
            });
            recalcularTotales();
        }
        modoConIva = incluyeIva;
    });
    return {activar, actualizarTotal, prepararFila, paginar, actualizarProveedor,
        modalAbierto: () => [modalEl, proveedorModal].some(elemento => elemento.classList.contains('show'))};
};

/* POS y Cotizaciones: eventos delegados, CSRF y guardado fuera del flujo de cobro. */
(function () {
    'use strict';
    function init() {
        document.querySelectorAll('[data-pos-history-toggle]').forEach(button => {
            button.addEventListener('click', () => {
                const card = button.closest('[data-pos-history-card]'); if (!card) return;
                const collapsed = card.classList.toggle('is-collapsed');
                button.setAttribute('aria-expanded', String(!collapsed));
                button.title = collapsed ? 'Expandir tarjeta' : 'Minimizar tarjeta';
                button.setAttribute('aria-label', button.title);
                const extra = document.getElementById(button.getAttribute('aria-controls'));
                if (extra) extra.setAttribute('aria-hidden', String(collapsed));
                const icon = button.querySelector('i'); if (icon) icon.className = collapsed ? 'bi bi-chevron-down' : 'bi bi-chevron-up';
            });
        });
        const form = document.getElementById('ventaForm');
        if (!form || form.dataset.documentosHandlersReady === 'true') return;
        form.dataset.documentosHandlersReady = 'true';
        const tipo = document.getElementById('posDocumentoTipo');
        const nombre = document.getElementById('posDocumentoNombre');
        const guardar = document.getElementById('posGuardarDocumento');
        const panel = document.getElementById('posCompartirPanel');
        const mensaje = document.getElementById('posDocumentoMensaje');
        const validez = document.getElementById('posFechaValidez');
        if (!tipo || !guardar) {
            console.error('[Cotizaciones] Plantilla incompatible: falta posDocumentoTipo/posGuardarDocumento.');
            return;
        }
        ['modalNuevoCliente', 'modalConfirmarVenta', 'posDetailModal'].forEach(id => {
            const el = document.getElementById(id); if (el && el.parentElement !== document.body) document.body.append(el);
        });
        const labels = {pos:'POS', factura_electronica:'Facturación Electrónica', cotizacion:'Cotización', orden_venta:'Orden de Venta'};
        let busy = false, saved = null, savedSnapshot = '', contact = null, contactId = '', contactFlight = null;
        let previousDisabled = new Map();
        const claveResultado = form.dataset.carritoMemoria + ':cotizacion-guardada';
        if (validez && !validez.value) {
            const d = new Date(); d.setDate(d.getDate() + 15);
            validez.value = [d.getFullYear(), String(d.getMonth()+1).padStart(2,'0'), String(d.getDate()).padStart(2,'0')].join('-');
        }
        function notice(text, success, toast) {
            if (mensaje) mensaje.textContent = text;
            if (toast && typeof window.erpToast === 'function') {
                window.erpToast(text, success ? 'success' : 'warning');
            }
        }
        function localURL(value) {
            if (!value) throw new Error('La ruta no está configurada. Instala cotizaciones/urls.py del parche.');
            const u = new URL(value, location.href);
            if (u.origin !== location.origin || !['http:', 'https:'].includes(u.protocol)) throw new Error('Ruta de documento no válida.');
            return u.href;
        }
        function recargarTrasGuardar(texto, exito, whatsappURL = '') {
            form.dispatchEvent(new Event('pos:cotizacion-guardada'));
            try {
                sessionStorage.removeItem(form.dataset.carritoMemoria);
                sessionStorage.setItem(claveResultado, JSON.stringify({
                    texto, exito, pdf: saved.pdf_url, detalle: saved.detalle_url, whatsappURL,
                }));
            } catch {
                // El carrito de esta pestaña ya está vacío.
            }
            location.reload();
        }
        function mostrarResultadoGuardado() {
            try {
                const resultado = JSON.parse(sessionStorage.getItem(claveResultado) || 'null');
                if (!resultado) return;
                sessionStorage.removeItem(claveResultado);
                const aviso = document.createElement('div');
                aviso.className = 'alert alert-' + (resultado.exito ? 'success' : 'warning');
                aviso.setAttribute('role', 'status');
                aviso.textContent = resultado.texto;
                const enlaces = [
                    [localURL(resultado.detalle), 'Ver cotización'],
                    [localURL(resultado.pdf), 'Descargar PDF'],
                ];
                if (resultado.whatsappURL && /^https:\/\/wa\.me\/[0-9]+\?text=/.test(resultado.whatsappURL)) {
                    enlaces.push([resultado.whatsappURL, 'Abrir WhatsApp']);
                }
                for (const [url, etiqueta] of enlaces) {
                    const enlace = document.createElement('a');
                    enlace.className = 'alert-link d-inline-block ms-2';
                    enlace.href = url;
                    enlace.textContent = etiqueta;
                    enlace.target = '_blank';
                    enlace.rel = 'noopener';
                    aviso.append(enlace);
                }
                document.querySelector('.pos-intro')?.after(aviso);
            } catch {
                // La página sigue disponible si el navegador bloquea el almacenamiento.
            }
        }
        function csrf() {
            const input = form.querySelector('[name="csrfmiddlewaretoken"]');
            if (!input || !input.value) throw new Error('Falta el token CSRF. Recarga la página.');
            return input.value;
        }
        async function json(url, options) {
            const response = await fetch(localURL(url), Object.assign({credentials:'same-origin'}, options));
            if (response.redirected) throw new Error('La sesión o los permisos requieren revisión. Recarga e inicia sesión.');
            if (!(response.headers.get('content-type') || '').includes('application/json')) {
                throw new Error(response.status === 403 ? 'Acceso rechazado (permisos o CSRF). Recarga la página.' :
                    'El servidor no devolvió JSON (HTTP ' + response.status + '). Revisa las rutas y el registro de Django.');
            }
            const result = await response.json();
            if (!response.ok) throw new Error(result.error || result.correo_error || 'Error HTTP ' + response.status);
            return result;
        }
        function customerId() { const c = document.getElementById('id_cliente'); return c ? c.value : ''; }
        function snapshot() {
            const keys = ['cliente','fecha_validez','descuento_porcentaje','observaciones','producto_id','cantidad','precio_unitario','descuento_item'];
            return JSON.stringify(Array.from(new FormData(form).entries()).filter(([key]) => keys.includes(key)));
        }
        function validate() {
            if (!customerId()) throw new Error('Selecciona un cliente antes de guardar la cotización.');
            const rows = Array.from(form.querySelectorAll('#itemsBody .item-fila'));
            if (!rows.length) throw new Error('Agrega al menos un producto a la cotización.');
            rows.forEach(row => {
                const id = row.querySelector('[name="producto_id"]');
                const qty = row.querySelector('[name="cantidad"]');
                const price = row.querySelector('[name="precio_unitario"]');
                if (!id || !id.value || !qty || !Number.isFinite(Number(qty.value)) || Number(qty.value) <= 0 ||
                    !price || price.value === '' || !Number.isFinite(Number(price.value)) || Number(price.value) < 0) {
                    throw new Error('Revisa producto, cantidad y precio de cada línea.');
                }
            });
            if (!validez || !/^\d{4}-\d{2}-\d{2}$/.test(validez.value)) throw new Error('Selecciona la fecha de validez.');
            const now = new Date();
            const today = [now.getFullYear(),String(now.getMonth()+1).padStart(2,'0'),String(now.getDate()).padStart(2,'0')].join('-');
            if (validez.value < today) throw new Error('La fecha de validez no puede estar en el pasado.');
        }
        async function selectedClient(force) {
            const id = customerId();
            if (!id) throw new Error('Selecciona un cliente.');
            if (!force && contact && contactId === id) return contact;
            if (contactFlight && contactFlight.id === id) return contactFlight.promise;
            const template = form.dataset.cotizacionClienteUrl;
            if (!template || !/\/0\//.test(template)) throw new Error('Falta la ruta para consultar el cliente seleccionado.');
            const promise = json(template.replace(/\/0\//, '/' + encodeURIComponent(id) + '/')).then(data => {
                if (customerId() !== id) throw new Error('El cliente cambió durante la consulta. Repite la acción.');
                contact = data; contactId = id; return data;
            });
            contactFlight = {id, promise};
            try { return await promise; } finally { if (contactFlight && contactFlight.promise === promise) contactFlight = null; }
        }
        function lock(active) {
            if (active) {
                previousDisabled = new Map();
                document.querySelectorAll('[data-pos-documento], [data-pos-action], #posGuardarDocumento').forEach(b => {
                    previousDisabled.set(b, b.disabled); b.disabled = true;
                });
                guardar.setAttribute('aria-busy', 'true');
            } else {
                previousDisabled.forEach((value, b) => { b.disabled = value; });
                guardar.removeAttribute('aria-busy');
            }
        }
        function update() {
            if (nombre) nombre.textContent = labels[tipo.value] || 'POS';
            tipo.disabled = tipo.value === 'pos';
            form.dispatchEvent(new Event('pos:documento-cambiado'));
            guardar.textContent = tipo.value === 'pos' ? 'Seleccionar método de pago' : 'Guardar ' + (labels[tipo.value] || 'documento').toLowerCase();
            if (panel) panel.hidden = !['cotizacion','orden_venta'].includes(tipo.value);
            const wrap = document.getElementById('posValidezWrap'); if (wrap) wrap.hidden = tipo.value !== 'cotizacion';
            // Los required ocultos no deben impedir el submit del POS antes de llegar al handler.
            if (validez) validez.required = false;
            document.querySelectorAll('[data-pos-documento]').forEach(b => {
                b.classList.toggle('active', b.dataset.posDocumento === tipo.value);
                b.setAttribute('aria-pressed', String(b.dataset.posDocumento === tipo.value));
            });
            notice(tipo.value === 'cotizacion' ? 'Cotización sin cobro ni movimientos de caja/inventario.' :
                tipo.value === 'pos' ? 'Confirma la venta con el flujo de pagos existente.' : 'Este documento requiere su backend específico.', false, false);
        }
        function links() {
            if (!mensaje || !saved) return;
            ['pdf_url','detalle_url'].forEach((key, i) => {
                const a = document.createElement('a'); a.href = localURL(saved[key]); a.target = '_blank'; a.rel = 'noopener';
                a.textContent = i ? ' Ver cotización' : ' Descargar PDF'; mensaje.append(a);
            });
        }
        async function ensureSaved(action) {
            const signature = snapshot();
            if (saved && savedSnapshot === signature) return false;
            const body = new FormData(form);
            body.set('tipo_documento', 'cotizacion'); body.set('accion_documento', action);
            const result = await json(form.dataset.cotizacionGuardarUrl, {
                method:'POST', body, headers:{'X-Requested-With':'XMLHttpRequest', 'X-CSRFToken':csrf()}
            });
            if (!result.id || !result.codigo) throw new Error('Respuesta de guardado incompleta. Revisa el historial antes de repetir.');
            saved = result; savedSnapshot = signature;
            if (snapshot() !== signature) throw new Error('Se guardó ' + result.codigo + ', pero cambiaste el carrito durante el guardado. Revisa el documento antes de enviarlo.');
            return true;
        }
        function phoneNumber(value) {
            const raw = String(value || '').trim();
            let digits = raw.replace(/\D/g, '');
            if (raw.startsWith('00')) digits = digits.slice(2);
            // ERP colombiano: móvil nacional; otras regiones deben registrar prefijo internacional.
            if (/^3\d{9}$/.test(digits)) digits = '57' + digits;
            if (!/^[1-9]\d{7,14}$/.test(digits)) throw new Error('Registra un teléfono válido con código de país para el cliente.');
            return digits;
        }
        async function execute(action) {
            if (busy) return;
            if (tipo.value === 'pos') {
                if (action === 'guardar') {
                    const button = document.getElementById('btnGuardar'); if (button) button.click();
                }
                return;
            }
            if (tipo.value !== 'cotizacion') {
                notice('La emisión de este tipo de documento aún no está conectada. No se registró una venta.', false, true); return;
            }
            let popup = null;
            // Abrir durante el clic evita que el navegador bloquee la pestaña tras await.
            if (['pdf','whatsapp'].includes(action)) { popup = window.open('about:blank', '_blank'); if (popup) popup.opener = null; }
            busy = true; lock(true);
            try {
                validate();
                notice('Procesando cotización…', false, false);
                const currentId = customerId();
                let client = null, phone = null;
                if (action === 'correo' || action === 'whatsapp') {
                    client = await selectedClient(true);
                    if (action === 'correo' && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(client.email || '')) throw new Error('El cliente no tiene un correo válido registrado.');
                    if (action === 'whatsapp') phone = phoneNumber(client.telefono);
                }
                if (customerId() !== currentId) throw new Error('El cliente cambió. Repite la acción.');
                const created = await ensureSaved(action);
                let text = 'Cotización ' + saved.codigo + ' guardada con éxito.';
                let success = true;
                if (action === 'correo' && !created) {
                    const body = new FormData(); body.set('csrfmiddlewaretoken', csrf());
                    const result = await json(saved.correo_url, {method:'POST', body,
                        headers:{'X-Requested-With':'XMLHttpRequest', 'X-CSRFToken':csrf()}});
                    Object.assign(saved, result);
                }
                if (action === 'correo' || created) {
                    success = !!saved.correo_enviado;
                    text = saved.correo_enviado ? 'Cotización ' + saved.codigo + ' guardada y enviada con éxito al correo del cliente ' + saved.correo_destinatario :
                        'Cotización ' + saved.codigo + ' guardada. ' + (saved.correo_error || 'No se confirmó el envío. Reintenta con Enviar por Correo.');
                }
                if (action === 'pdf') {
                    const dest = new URL(localURL(saved.pdf_url)); dest.searchParams.set('imprimir','1');
                    if (popup) popup.location.replace(dest.href);
                    text += ' PDF listo para imprimir desde el visor del navegador.';
                    if (!popup) text += ' Permite ventanas emergentes o usa Descargar PDF.';
                }
                let whatsappURL = '';
                if (action === 'whatsapp') {
                    const total = Number(saved.total);
                    const amount = Number.isFinite(total) ? new Intl.NumberFormat('es-CO', {style:'currency',currency:'COP'}).format(total) : String(saved.total);
                    const message = 'Hola ' + client.nombre + ', te compartimos los detalles de tu cotización ' + saved.codigo + ' por un valor de ' + amount + '. ¡Gracias por preferirnos!';
                    const dest = 'https://wa.me/' + phone + '?text=' + encodeURIComponent(message);
                    if (popup) popup.location.replace(dest);
                    else whatsappURL = dest;
                    text += ' Adjunta el PDF manualmente en WhatsApp; el enlace abre un mensaje, no envía archivos.';
                }
                recargarTrasGuardar(text, success, whatsappURL);
            } catch (error) {
                if (popup) popup.close();
                console.error('[Cotizaciones] Fallo de acción:', action, error);
                notice(error.message || 'No se pudo completar la operación.', false, true);
                if (saved) links();
            } finally { busy = false; lock(false); }
        }
        // Delegación: clic en iconos/textos y controles renderizados posteriormente.
        document.addEventListener('click', e => {
            const target = e.target instanceof Element ? e.target.closest('[data-pos-documento], [data-pos-action], #posGuardarDocumento') : null;
            if (!target || target.disabled) return;
            if (target.matches('[data-pos-documento]')) {
                e.preventDefault();
                if (busy || document.querySelector('.modal.show')) return;
                if (!labels[target.dataset.posDocumento]) return;
                tipo.value = target.dataset.posDocumento; update();
                const dropdown = document.getElementById('posDocumentoSelector');
                if (window.bootstrap && dropdown) window.bootstrap.Dropdown.getOrCreateInstance(dropdown).hide();
            } else {
                e.preventDefault(); e.stopImmediatePropagation();
                execute(target.dataset.posAction || 'guardar');
            }
        }, true);
        form.addEventListener('submit', e => {
            if (tipo.value === 'pos') {
                tipo.disabled = true;
                const modal = document.getElementById('modalConfirmarVenta');
                if (modal && modal.classList.contains('show') && form.querySelector('#pagosHiddenInputs [name=pago_metodo]')) return;
            }
            e.preventDefault(); e.stopImmediatePropagation(); execute('guardar');
        }, true);
        document.addEventListener('keydown', e => {
            if (tipo.value === 'pos' || document.querySelector('.modal.show')) return;
            if (e.key === 'F9' || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's')) {
                e.preventDefault(); e.stopImmediatePropagation(); execute('guardar');
            }
        }, true);
        document.addEventListener('click', e => {
            const target = e.target instanceof Element ? e.target.closest('#btnGuardar, #modalConfirmarVenta button') : null;
            if (tipo.value !== 'pos' && target && !target.matches('[data-bs-dismiss]')) {
                e.preventDefault(); e.stopImmediatePropagation(); execute('guardar');
            }
        }, true);
        const modal = document.getElementById('modalConfirmarVenta');
        if (modal) modal.addEventListener('show.bs.modal', e => { if (tipo.value !== 'pos') e.preventDefault(); });
        // No reinicializar id_cliente al cambiar tipo de documento.
        const select = document.getElementById('id_cliente');
        if (select) select.addEventListener('change', () => { contact = null; contactId = ''; });
        tipo.value = 'pos'; update();
        mostrarResultadoGuardado();
        form.dataset.documentosHandlersVersion = 'handlers-20261003-1';
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, {once:true});
    else init();
})();

(() => {
    'use strict';
    const $ = id => document.getElementById(id);
    const raiz = $('editorTienda');
    const inicial = JSON.parse($('editor-inicial').textContent);
    const clonar = valor => JSON.parse(JSON.stringify(valor));
    const uid = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), n => n.toString(16).padStart(2, '0')).join('');
    let documento = inicial.documento, revision = inicial.revision, versiones = inicial.historial;
    let historial = versiones.find(v => v.conversacion.length)?.conversacion || [];
    let pagina = 'inicio', seleccionado = null, propuesta = null, previaLibre = false;
    let antes = [], despues = [], sucio = false, ocupado = false, peticionPrevia, temporizador, arrastre;
    const marco = $('edMarco'), lienzo = $('edLienzo');
    const estado = mensaje => { $('edEstado').textContent = mensaje; };
    const dispositivo = () => $('edDispositivo').value;
    const actual = () => documento.paginas.find(p => p.slug === pagina) || documento.paginas[0];
    const bloque = () => actual().bloques.find(b => b.id === seleccionado);
    const etiqueta = clave => ({
        principal: 'Color principal', secundario: 'Color secundario', fondo: 'Fondo de página',
        superficie: 'Fondo del bloque', texto: 'Texto', color_texto: 'Color del texto', color_boton: 'Color del botón',
        fuente: 'Tipografía', radio: 'Esquinas', margen: 'Margen exterior', espacio: 'Espaciado',
        alto: 'Altura mínima', ancho: 'Ancho máximo', titulos: 'Tamaño de títulos',
        tamano: 'Tamaño de texto', boton: 'Texto del botón', imagen: 'URL de imagen', enlace: 'URL del enlace',
    })[clave] || clave[0].toUpperCase() + clave.slice(1);
    function crear(tag, texto, clase) {
        const nodo = document.createElement(tag);
        if (texto) nodo.textContent = texto;
        if (clase) nodo.className = clase;
        return nodo;
    }
    function boton(texto, accion, clase = 'btn btn-sm btn-outline-secondary') {
        const nodo = crear('button', texto, clase);
        nodo.type = 'button';
        nodo.addEventListener('click', accion);
        return nodo;
    }
    function opciones(select, valores, activo, vacio) {
        const nodos = Object.entries(valores).map(([valor, nombre]) => new Option(nombre, valor));
        if (vacio) nodos.unshift(new Option(vacio, ''));
        select.replaceChildren(...nodos);
        select.value = activo ?? '';
    }
    function permitido() {
        if (ocupado || propuesta) {
            estado(propuesta ? 'Acepta o rechaza la propuesta primero.' : 'Hay una operación en curso.');
            return false;
        }
        return true;
    }
    function cambiar(fn, refrescar = true) {
        if (!permitido()) return;
        antes.push(clonar(documento));
        antes = antes.slice(-50);
        despues = [];
        try { fn(); }
        catch (error) { documento = antes.pop(); estado(error.message); return; }
        sucio = true;
        estado('Cambios sin guardar');
        if (refrescar) dibujar();
        else {
            botonesHistoria();
            programarVista();
        }
    }
    function botonesHistoria() {
        $('edDeshacer').disabled = !antes.length;
        $('edRehacer').disabled = !despues.length;
    }
    function mover(origen, destino) {
        const lista = actual().bloques;
        const desde = lista.findIndex(b => b.id === origen);
        destino = Math.min(destino, lista.length - 1);
        if (desde < 0 || destino < 0 || desde === destino) return;
        cambiar(() => {
            const [elemento] = lista.splice(desde, 1);
            lista.splice(destino, 0, elemento);
        });
    }
    function agregar(tipo, posicion = actual().bloques.length) {
        if (actual().bloques.length >= 40) return estado('Esta página llegó al límite de bloques.');
        cambiar(() => {
            seleccionado = uid();
            actual().bloques.splice(posicion, 0, {id: seleccionado, tipo, props: {}, responsive: {}});
        });
    }
    function elegir(id) {
        if (!permitido()) return;
        seleccionado = id;
        pintarEstructura();
        pintarPropiedades();
        resaltar();
    }
    function pintarEstructura() {
        $('edBloques').replaceChildren(...actual().bloques.map((b, i) => {
            const li = crear('li');
            const nombre = boton(inicial.componentes[b.tipo], () => elegir(b.id),
                'btn btn-sm ' + (seleccionado === b.id ? 'btn-primary' : 'btn-outline-secondary'));
            nombre.draggable = true;
            nombre.addEventListener('dragstart', e => iniciarArrastre(e, {id: b.id}));
            li.addEventListener('dragover', e => e.preventDefault());
            li.addEventListener('drop', e => soltar(e, i));
            const arriba = boton('↑', () => mover(b.id, i - 1));
            arriba.title = arriba.ariaLabel = 'Subir componente';
            const abajo = boton('↓', () => mover(b.id, i + 1));
            abajo.title = abajo.ariaLabel = 'Bajar componente';
            li.append(nombre, arriba, abajo);
            return li;
        }));
    }
    function iniciarArrastre(e, dato) {
        arrastre = dato;
        e.dataTransfer.setData('text/plain', dato.id || dato.tipo);
    }
    function soltar(e, indice) {
        e.preventDefault();
        if (!arrastre) return;
        if (arrastre.id) mover(arrastre.id, indice);
        else agregar(arrastre.tipo, indice);
        arrastre = null;
    }
    function pintarPropiedades() {
        const b = bloque();
        const vista = dispositivo();
        const ajustes = b ? (vista === 'escritorio' ? b.props : b.responsive[vista] || {}) : documento.estilo;
        const panel = $('edProps');
        $('edPropTitulo').textContent = b ? inicial.componentes[b.tipo] + (vista === 'escritorio' ? '' : ' · ' + vista) : 'Diseño global';
        panel.replaceChildren();
        if (!b) {
            const tema = crear('select', '', 'form-select form-select-sm');
            opciones(tema, inicial.temas, documento.tema);
            propiedad(panel, 'Tema base', tema);
            tema.addEventListener('change', () => cambiar(() => { documento.tema = tema.value; }));
        }
        const grupos = [
            ...inicial.colores.map(c => [c, 'color']),
            ...Object.keys(inicial.opciones).map(c => [c, 'opcion']),
            ...Object.keys(inicial.numeros).map(c => [c, 'numero']),
        ];
        if (b && vista === 'escritorio') grupos.unshift(...Object.keys(inicial.textos).map(c => [c, 'contenido']));
        grupos.forEach(([clave, tipo]) => {
            const campo = clave;
            let input = crear(tipo === 'opcion' ? 'select' : tipo === 'contenido' && clave === 'texto' ? 'textarea' : 'input',
                '', tipo === 'opcion' ? 'form-select form-select-sm' : 'form-control form-control-sm');
            if (tipo === 'opcion') {
                opciones(input, Object.fromEntries(inicial.opciones[clave].map(v => [v, v.replaceAll('_', ' ')])), ajustes[campo], 'Heredar');
            } else {
                input.value = ajustes[campo] ?? '';
                if (tipo === 'numero') {
                    input.type = 'number';
                    [input.min, input.max] = inicial.numeros[clave];
                    input.step = 1;
                    input.placeholder = 'Heredar';
                } else if (tipo === 'contenido') {
                    input.maxLength = inicial.textos[clave];
                } else {
                    input.placeholder = '#000000';
                    input.pattern = '#[0-9a-fA-F]{6}';
                }
            }
            let control = input;
            if (tipo === 'color') {
                const visual = crear('input', '', 'form-control form-control-color');
                visual.type = 'color';
                visual.ariaLabel = 'Elegir color de ' + clave;
                visual.value = ajustes[campo] || '#1753c7';
                visual.addEventListener('input', () => { input.value = visual.value; });
                visual.addEventListener('change', () => input.dispatchEvent(new Event('change')));
                control = crear('div', '', 'ed-color');
                control.append(visual, input);
            }
            propiedad(panel, etiqueta(clave), input, control);
            if (clave === 'imagen' && tipo === 'contenido') {
                const archivo = crear('input', '', 'form-control form-control-sm');
                archivo.type = 'file';
                archivo.accept = 'image/jpeg,image/png,image/webp';
                propiedad(panel, 'Subir imagen', archivo);
                archivo.addEventListener('change', async () => {
                    if (!archivo.files.length || !permitido()) return;
                    const datos = new FormData();
                    datos.append('imagen', archivo.files[0]);
                    ocupado = true;
                    estado('Subiendo imagen…');
                    try {
                        const respuesta = await fetch(raiz.dataset.imagenUrl, {
                            method: 'POST', body: datos,
                            headers: {'X-CSRFToken': raiz.querySelector('[name=csrfmiddlewaretoken]').value},
                        });
                        const datosImagen = await respuesta.json();
                        if (!respuesta.ok) throw new Error(datosImagen.error);
                        input.value = datosImagen.url;
                    } catch (error) {
                        estado(error.message);
                        return;
                    } finally { ocupado = false; archivo.value = ''; }
                    input.dispatchEvent(new Event('change'));
                });
            }
            input.addEventListener('change', () => {
                if (!input.reportValidity()) return;
                const valor = input.value;
                cambiar(() => {
                    const destino = b && vista !== 'escritorio' ? (b.responsive[vista] ||= {}) : ajustes;
                    if (valor === '') delete destino[campo];
                    else destino[campo] = tipo === 'numero' ? Number(valor) : valor;
                }, false);
            });
        });
        if (b) {
            panel.append(boton('Duplicar componente', () => {
                if (actual().bloques.length >= 40) return estado('Esta página llegó al límite de bloques.');
                cambiar(() => {
                    const copia = {...clonar(b), id: uid()};
                    actual().bloques.splice(actual().bloques.indexOf(b) + 1, 0, copia);
                    seleccionado = copia.id;
                });
            }), boton('Eliminar', () => cambiar(() => {
                actual().bloques = actual().bloques.filter(item => item.id !== b.id);
                seleccionado = null;
            }), 'btn btn-sm btn-outline-danger ms-1'));
        }
    }
    function propiedad(panel, nombre, input, control = input) {
        input.id = 'prop-' + uid();
        const grupo = crear('div', '', 'ed-property');
        const label = crear('label', nombre);
        label.htmlFor = input.id;
        grupo.append(label, control);
        panel.append(grupo);
    }
    function pintarVersiones() {
        $('edVersiones').replaceChildren(...versiones.map(v => {
            const li = crear('li');
            li.append(boton('V' + v.numero + ' · ' + v.accion, () => {
                if (confirm('¿Restaurar esta versión como borrador?')) persistir('restaurar', {version: v.numero});
            }));
            if (v.conversacion.length) {
                const detalles = crear('details');
                detalles.append(crear('summary', 'Historial de IA'));
                v.conversacion.forEach(t => detalles.append(crear('p', t.usuario + ' → ' + t.respuesta)));
                li.append(detalles);
            }
            return li;
        }));
    }
    function dibujar() {
        pagina = actual().slug;
        opciones($('edPaginas'), Object.fromEntries(documento.paginas.map(p => [p.slug, p.nombre])), pagina);
        $('edEliminarPagina').disabled = pagina === 'inicio';
        pintarEstructura();
        pintarPropiedades();
        pintarVersiones();
        botonesHistoria();
        programarVista();
    }
    async function solicitar(datos, signal) {
        const respuesta = await fetch(raiz.dataset.url, {
            method: 'POST', signal, credentials: 'same-origin',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': raiz.querySelector('[name=csrfmiddlewaretoken]').value},
            body: JSON.stringify(datos),
        });
        if (!respuesta.ok || respuesta.redirected) {
            let mensaje = 'No se pudo completar la operación.';
            try { mensaje = (await respuesta.json()).error || mensaje; } catch {}
            throw new Error(mensaje);
        }
        return respuesta;
    }
    function programarVista() {
        clearTimeout(temporizador);
        if (peticionPrevia) peticionPrevia.abort();
        temporizador = setTimeout(async () => {
            const controller = new AbortController();
            peticionPrevia = controller;
            try {
                const respuesta = await solicitar({accion: 'previa', documento: propuesta || documento, pagina}, controller.signal);
                const html = await respuesta.text();
                if (controller.signal.aborted) return;
                const desplazamiento = lienzo.contentWindow?.scrollY || 0;
                lienzo.addEventListener('load', () => lienzo.contentWindow?.scrollTo(0, desplazamiento), {once: true});
                lienzo.srcdoc = html;
            } catch (error) {
                if (error.name !== 'AbortError') estado(error.message);
            }
        }, 180);
        ajustarMarco();
    }
    function ajustarMarco() {
        const ancho = {escritorio: 1200, tablet: 768, movil: 390}[dispositivo()];
        const escala = Math.min(1, marco.parentElement.clientWidth / ancho - 16 / ancho);
        if (escala <= 0) return;
        marco.style.width = ancho * escala + 'px';
        marco.style.height = '680px';
        lienzo.style.width = ancho + 'px';
        lienzo.style.height = 680 / escala + 'px';
        lienzo.style.transform = 'scale(' + escala + ')';
    }
    function resaltar() {
        lienzo.contentDocument?.querySelectorAll('[data-bloque]').forEach(el => {
            el.style.outline = !previaLibre && el.dataset.bloque === seleccionado ? '2px solid #1753c7' : '';
            el.style.outlineOffset = '-2px';
        });
    }
    lienzo.addEventListener('load', () => {
        const vista = lienzo.contentDocument;
        if (!vista) return;
        vista.addEventListener('click', e => {
            e.preventDefault();
            if (!previaLibre) {
                const nodo = e.target.closest('[data-bloque]');
                if (nodo) elegir(nodo.dataset.bloque);
            }
        });
        vista.querySelectorAll('[data-bloque]').forEach((el, i) => {
            el.draggable = !previaLibre;
            el.addEventListener('dragstart', e => { if (!previaLibre) iniciarArrastre(e, {id: el.dataset.bloque}); });
            el.addEventListener('dragover', e => { if (!previaLibre) e.preventDefault(); });
            el.addEventListener('drop', e => { if (!previaLibre) soltar(e, i); });
        });
        resaltar();
    });
    new ResizeObserver(ajustarMarco).observe(marco.parentElement);

    async function persistir(accion, extra = {}) {
        if (!permitido()) return;
        ocupado = true;
        estado('Guardando…');
        try {
            const respuesta = await solicitar({accion, documento, revision, conversacion: historial, ...extra});
            const datos = await respuesta.json();
            if (accion === 'restaurar') {
                antes.push(clonar(documento));
                despues = [];
                historial = [];
            }
            ({documento, revision, historial: versiones} = datos);
            sucio = false;
            estado(accion === 'publicar' ? 'Diseño publicado' : 'Borrador guardado');
            dibujar();
        } catch (error) { estado(error.message); }
        finally { ocupado = false; }
    }
    $('edGuardar').onclick = () => persistir('guardar');
    $('edPublicar').onclick = () => {
        if (confirm('¿Publicar este borrador para tus clientes?')) persistir('publicar', {confirmar: true});
    };
    $('edDeshacer').onclick = () => {
        if (!permitido() || !antes.length) return;
        despues.push(documento); documento = antes.pop(); sucio = true; estado('Cambios sin guardar'); dibujar();
    };
    $('edRehacer').onclick = () => {
        if (!permitido() || !despues.length) return;
        antes.push(documento); documento = despues.pop(); sucio = true; estado('Cambios sin guardar'); dibujar();
    };
    $('edPaginas').onchange = e => {
        if (!permitido()) { e.target.value = pagina; return; }
        pagina = e.target.value; seleccionado = null; dibujar();
    };
    $('edAgregarPagina').onclick = () => {
        if (!permitido() || documento.paginas.length >= 12) return;
        const nombre = prompt('Nombre de la página')?.trim();
        if (!nombre) return;
        cambiar(() => {
            pagina = uid(); seleccionado = null;
            documento.paginas.push({slug: pagina, nombre: nombre.slice(0, 80), bloques: []});
        });
    };
    $('edRenombrar').onclick = () => {
        const nombre = prompt('Nombre de la página', actual().nombre)?.trim();
        if (nombre) cambiar(() => { actual().nombre = nombre.slice(0, 80); });
    };
    $('edEliminarPagina').onclick = () => {
        if (pagina !== 'inicio' && confirm('¿Eliminar esta página del borrador?')) cambiar(() => {
            documento.paginas = documento.paginas.filter(p => p.slug !== pagina); pagina = 'inicio'; seleccionado = null;
        });
    };
    $('edGlobal').onclick = () => elegir(null);
    $('edDispositivo').onchange = () => { pintarPropiedades(); ajustarMarco(); };
    $('edPrevia').onclick = () => {
        previaLibre = !previaLibre;
        raiz.classList.toggle('ed-preview', previaLibre);
        $('edPrevia').textContent = previaLibre ? 'Volver al editor' : 'Vista previa';
        programarVista();
    };
    opciones($('edPlantillas'), inicial.nombresPlantillas, 'general');
    $('edAplicarPlantilla').onclick = () => {
        const base = clonar(inicial.plantillas[$('edPlantillas').value]);
        if (confirm('¿Aplicar esta plantilla a Inicio? Los bloques existentes del mismo tipo se conservan.')) cambiar(() => {
            const inicio = documento.paginas.find(p => p.slug === 'inicio');
            const disponibles = [...inicio.bloques];
            const ordenados = base.paginas[0].bloques.map(b => {
                const indice = disponibles.findIndex(existe => existe.tipo === b.tipo);
                return indice < 0 ? {...b, id: uid()} : disponibles.splice(indice, 1)[0];
            });
            if (ordenados.length + disponibles.length > 40) throw new Error('Esta página superaría el límite de bloques.');
            inicio.bloques = [...ordenados, ...disponibles];
            documento.tema = base.tema; documento.estilo = {...documento.estilo, ...base.estilo};
            pagina = 'inicio'; seleccionado = null;
        });
    };
    $('edComponentes').replaceChildren(...Object.entries(inicial.componentes).map(([tipo, nombre]) => {
        const el = boton(nombre, () => agregar(tipo));
        el.draggable = true;
        el.addEventListener('dragstart', e => iniciarArrastre(e, {tipo}));
        return el;
    }));
    const canvas = marco.parentElement;
    canvas.addEventListener('dragover', e => e.preventDefault());
    canvas.addEventListener('drop', e => soltar(e, actual().bloques.length));
    window.addEventListener('dragend', () => { arrastre = null; });
    window.addEventListener('beforeunload', e => { if (sucio || propuesta) e.preventDefault(); });

    const dialogo = $('edDialogoIA');
    function pintarConversacion() {
        $('edConversacion').replaceChildren(...historial.map(t => crear('p', 'Tú: ' + t.usuario + '\nIA: ' + t.respuesta)));
    }
    function abrirIA() {
        const ambitos = {global: 'Toda la tienda'};
        if (bloque()) ambitos.bloque = inicial.componentes[bloque().tipo] + ' · ' + dispositivo();
        opciones($('edAlcance'), ambitos, bloque() ? 'bloque' : 'global');
        pintarConversacion();
        dialogo.showModal();
    }
    $('edAbrirIA').onclick = () => { if (permitido()) abrirIA(); };
    $('edAjustarIA').onclick = () => { if (propuesta && !ocupado) abrirIA(); };
    $('edCerrarIA').onclick = () => dialogo.close();
    $('edEnviarIA').onclick = async () => {
        if (ocupado) return;
        const instruccion = $('edInstruccion').value.trim();
        if (!instruccion.length) return;
        ocupado = true;
        $('edEnviarIA').disabled = true;
        try {
            const respuesta = await solicitar({accion: 'ia', documento: propuesta || documento, pagina,
                seleccion: seleccionado, alcance: $('edAlcance').value, dispositivo: dispositivo(),
                instruccion, conversacion: historial});
            const datos = await respuesta.json();
            historial = [...historial, {usuario: instruccion, respuesta: datos.mensaje}].slice(-20);
            sucio = true;
            $('edInstruccion').value = '';
            pintarConversacion();
            if (datos.cambios) {
                propuesta = datos.documento;
                dialogo.close();
                $('edPropuesta').hidden = false;
                estado(datos.mensaje);
                programarVista();
            }
        } catch (error) {
            $('edConversacion').append(crear('p', error.message, 'text-danger'));
        } finally { ocupado = false; $('edEnviarIA').disabled = false; }
    };
    $('edAceptarIA').onclick = () => {
        if (!propuesta || ocupado) return;
        const copia = propuesta; propuesta = null; $('edPropuesta').hidden = true;
        cambiar(() => { documento = copia; });
    };
    $('edRechazarIA').onclick = () => {
        if (!propuesta || ocupado) return;
        propuesta = null; $('edPropuesta').hidden = true; programarVista(); estado('Propuesta descartada');
    };
    dibujar();
})();

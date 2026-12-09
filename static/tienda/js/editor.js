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
    let autoguardado, posicionBiblioteca = 0;
    let publicado = inicial.publicado, pendientePublicar = inicial.pendientePublicar;
    const biblioteca = $('edBiblioteca');
    const marco = $('edMarco'), lienzo = $('edLienzo');
    const estado = mensaje => { $('edEstado').textContent = mensaje; };
    const dispositivo = () => $('edDispositivo').value;
    const actual = () => documento.paginas.find(p => p.slug === pagina) || documento.paginas[0];
    const bloque = () => actual().bloques.find(b => b.id === seleccionado);
    const etiqueta = clave => ({
        principal: 'Color principal', secundario: 'Color secundario', fondo: 'Fondo de página',
        superficie: 'Fondo del bloque', texto: 'Texto', color_texto: 'Color del texto', color_boton: 'Color del botón',
        fuente: 'Tipografía de cuerpo', fuente_titulos: 'Tipografía de títulos', radio: 'Esquinas', margen: 'Margen exterior', espacio: 'Espaciado',
        alto: 'Altura mínima', ancho: 'Ancho máximo', titulos: 'Tamaño de títulos',
        tamano: 'Tamaño de texto', boton: 'Texto del botón', imagen: 'Imagen', enlace: 'Destino del botón',
        subtitulo: 'Subtítulo', video: 'Enlace de video MP4 o WebM', categoria: 'Filtrar por categoría',
        producto: 'Producto', aspecto: 'Proporción de la foto', imagen_ajuste: 'Ajuste de imagen',
        compra_rapida: 'Agregar al carrito', etiquetas: 'Etiqueta de novedades', segunda_foto: 'Segunda foto al pasar el cursor',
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
    function mostrarPublicacion() {
        $('edPublicacion').textContent = publicado
            ? (pendientePublicar || sucio ? 'Publicado · Borrador con cambios' : 'Publicado · Al día')
            : 'Borrador · Aún sin publicar';
    }
    function guardarLuego() {
        clearTimeout(autoguardado);
        autoguardado = setTimeout(() => {
            if (!sucio) return;
            if (ocupado || propuesta) return guardarLuego();
            if (document.activeElement?.matches('#edProps input, #edProps textarea, #edProps select')) return guardarLuego();
            persistir('guardar');
        }, 4500);
    }
    function marcarCambios() {
        sucio = true;
        mostrarPublicacion();
        estado('Cambios en el borrador');
        guardarLuego();
    }
    function cambiar(fn, refrescar = true) {
        if (!permitido()) return;
        antes.push(clonar(documento));
        antes = antes.slice(-50);
        despues = [];
        try { fn(); }
        catch (error) { documento = antes.pop(); estado(error.message); return; }
        marcarCambios();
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
            actual().bloques.splice(posicion, 0, {id: seleccionado, tipo, props: clonar(inicial.ejemplos[tipo] || {}), responsive: {}});
        });
    }
    function abrirBiblioteca(posicion = actual().bloques.length) {
        if (!permitido()) return;
        posicionBiblioteca = posicion;
        if (!biblioteca.open) biblioteca.showModal();
    }
    function duplicar(b) {
        if (actual().bloques.length >= 40) return estado('Esta página llegó al límite de bloques.');
        cambiar(() => {
            const copia = {...clonar(b), id: uid()};
            actual().bloques.splice(actual().bloques.indexOf(b) + 1, 0, copia);
            seleccionado = copia.id;
        });
    }
    function ocultar(b) {
        cambiar(() => { b.oculto = !b.oculto; });
    }
    function eliminar(b) {
        if (!confirm('¿Eliminar esta sección del borrador?')) return;
        cambiar(() => {
            actual().bloques = actual().bloques.filter(item => item.id !== b.id);
            seleccionado = null;
        });
    }
    function elegir(id, campo) {
        if (!permitido()) return;
        seleccionado = id;
        pintarEstructura();
        pintarPropiedades();
        resaltar();
        if (campo) {
            const control = $('edProps').querySelector('[data-ed-prop="' + campo + '"]');
            control?.scrollIntoView({block: 'nearest'});
            control?.focus({preventScroll: true});
            if (control?.matches('input[type=text], textarea')) control.select();
        }
    }
    function pintarEstructura() {
        $('edBloques').replaceChildren(...actual().bloques.map((b, i) => {
            const li = crear('li');
            const nombre = boton(inicial.componentes[b.tipo] + (b.oculto ? ' · Oculta' : ''), () => elegir(b.id),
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
            const paletas = crear('div', '', 'ed-paletas');
            for (const [nombre, colores] of Object.entries(inicial.paletas)) {
                const muestra = boton(nombre, () => cambiar(() => Object.assign(documento.estilo, colores)));
                for (const color of [colores.principal, colores.secundario, colores.fondo]) {
                    const tono = crear('span');
                    tono.style.backgroundColor = color;
                    tono.setAttribute('aria-hidden', 'true');
                    muestra.append(tono);
                }
                paletas.append(muestra);
            }
            panel.append(paletas);
            const fuentes = crear('div', '', 'ed-paletas');
            for (const [nombre, titular, cuerpo] of [
                ['Moderna', 'moderna', 'moderna'], ['Editorial', 'clasica', 'moderna'],
                ['Cercana', 'redondeada', 'moderna'],
            ]) {
                fuentes.append(boton(nombre, () => cambiar(() => {
                    documento.estilo.fuente_titulos = titular;
                    documento.estilo.fuente = cuerpo;
                })));
            }
            panel.append(fuentes);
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
        if (b) {
            const campos = inicial.contenidoPorBloque[b.tipo] || inicial.contenidoComun;
            grupos.unshift(...campos.map(c => [c, 'contenido']));
        }
        grupos.forEach(([clave, tipo]) => {
            const campo = clave;
            const valores = tipo === 'contenido' ? b.props : ajustes;
            let input = crear(tipo === 'opcion' ? 'select' : tipo === 'contenido' && clave === 'texto' ? 'textarea' : 'input',
                '', tipo === 'opcion' ? 'form-select form-select-sm' : 'form-control form-control-sm');
            if (clave === 'categoria' || clave === 'producto') {
                input = crear('select', '', 'form-select form-select-sm');
                opciones(input, clave === 'categoria' ? inicial.categorias : inicial.productos, valores[campo], 'Todos');
            } else if (tipo === 'opcion') {
                opciones(input, Object.fromEntries(inicial.opciones[clave].map(v => [v, v.replaceAll('_', ' ')])), ajustes[campo], 'Heredar');
            } else {
                input.value = valores[campo] ?? '';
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
            const presets = {
                alineacion: [['Izquierda', 'izquierda'], ['Centro', 'centro'], ['Derecha', 'derecha']],
                espacio: [['Compacto', '12'], ['Normal', '28'], ['Amplio', '52']],
                tamano: [['S', '13'], ['M', '16'], ['L', '20'], ['XL', '26']],
                botones: [['Sólido', 'solido'], ['Contorno', 'contorno'], ['Píldora', 'pildora']],
            };
            if (presets[clave]) {
                const fila = crear('div', '', 'ed-presets');
                const controles = presets[clave].map(([nombre, valor]) => {
                    const opcion = boton(nombre, () => {
                        input.value = valor;
                        input.dispatchEvent(new Event('change'));
                        actualizar();
                    });
                    fila.append(opcion);
                    return [opcion, valor];
                });
                function actualizar() {
                    controles.forEach(([el, valor]) => el.setAttribute('aria-pressed', String(input.value === valor)));
                }
                actualizar();
                input.addEventListener('change', actualizar);
                control = crear('div');
                control.append(fila, input);
            }
            input.dataset.edProp = campo;
            propiedad(panel, etiqueta(clave), input, control);
            if (clave === 'imagen' && tipo === 'contenido') {
                if (input.value) {
                    const miniatura = crear('img', '', 'ed-imagen-preview');
                    miniatura.src = input.value;
                    miniatura.alt = 'Imagen de la sección';
                    miniatura.referrerPolicy = 'no-referrer';
                    panel.append(miniatura);
                }
                const medios = new Map(inicial.imagenesCatalogo.map(foto => [foto.url, foto.nombre]));
                for (const pagina of documento.paginas) {
                    for (const seccion of pagina.bloques) {
                        if (seccion.props.imagen && !medios.has(seccion.props.imagen)) {
                            medios.set(seccion.props.imagen, seccion.props.titulo || inicial.componentes[seccion.tipo]);
                        }
                    }
                }
                if (medios.size) {
                    const galeria = crear('details', '', 'ed-galeria-imagenes');
                    galeria.append(crear('summary', 'Usar imagen existente'));
                    const miniaturas = crear('div', '', 'ed-galeria-cuadricula');
                    for (const [url, nombre] of medios) {
                        const elegirImagen = boton('', () => {
                            input.value = url;
                            input.dispatchEvent(new Event('change'));
                            pintarPropiedades();
                        });
                        const imagen = crear('img');
                        imagen.src = url;
                        imagen.alt = '';
                        imagen.loading = 'lazy';
                        imagen.referrerPolicy = 'no-referrer';
                        elegirImagen.title = elegirImagen.ariaLabel = 'Usar imagen de ' + nombre;
                        elegirImagen.append(imagen);
                        miniaturas.append(elegirImagen);
                    }
                    galeria.append(miniaturas);
                    panel.append(galeria);
                }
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
                    pintarPropiedades();
                });
            }
            input.addEventListener('change', () => {
                if (!input.reportValidity()) return;
                const valor = input.value;
                cambiar(() => {
                    const destino = tipo !== 'contenido' && b && vista !== 'escritorio'
                        ? (b.responsive[vista] ||= {}) : valores;
                    if (valor === '') delete destino[campo];
                    else destino[campo] = tipo === 'numero' ? Number(valor) : valor;
                }, false);
            });
        });
        if (b) {
            panel.append(boton('Duplicar', () => duplicar(b)),
                boton(b.oculto ? 'Mostrar' : 'Ocultar', () => ocultar(b)),
                boton('Eliminar', () => eliminar(b), 'btn btn-sm btn-outline-danger'));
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
            el.toggleAttribute('data-ed-seleccion', !previaLibre && el.dataset.bloque === seleccionado);
        });
    }
    lienzo.addEventListener('load', () => {
        const vista = lienzo.contentDocument;
        if (!vista) return;
        vista.addEventListener('click', e => {
            const destino = e.target;
            if (destino.closest('a, form')) e.preventDefault();
            if (!previaLibre && !destino.closest('.ed-controles-lienzo, .ed-insertar-lienzo')) {
                e.preventDefault();
                const nodo = destino.closest('[data-bloque]');
                if (nodo) elegir(nodo.dataset.bloque, destino.closest('[data-ed-campo]')?.dataset.edCampo);
            }
        });
        vista.addEventListener('dragend', () => { arrastre = null; });
        if (!previaLibre) {
            const estilo = vista.createElement('style');
            estilo.textContent = `
                [data-bloque]{position:relative}
                .ed-controles-lienzo{position:absolute;z-index:5;right:.35rem;top:.35rem;
                    display:flex;flex-wrap:wrap;gap:.2rem;visibility:hidden;background:#fff;padding:.2rem;border-radius:.45rem}
                [data-bloque]:hover>.ed-controles-lienzo,[data-bloque]:focus-within>.ed-controles-lienzo,
                [data-bloque][data-ed-seleccion]>.ed-controles-lienzo{visibility:visible}
                .ed-insertar-lienzo{display:block;margin:.28rem auto}
            `;
            vista.head.append(estilo);
            vista.querySelectorAll('[data-bloque]').forEach((el, i) => {
                const b = actual().bloques.find(item => item.id === el.dataset.bloque);
                if (!b) return;
                const barra = crear('div', '', 'ed-controles-lienzo');
                const arrastrar = boton('↕', () => elegir(b.id));
                arrastrar.ariaLabel = 'Arrastrar sección';
                arrastrar.draggable = true;
                arrastrar.addEventListener('dragstart', e => iniciarArrastre(e, {id: b.id}));
                const comandos = [
                    ['↑', 'Subir', () => mover(b.id, i - 1)],
                    ['↓', 'Bajar', () => mover(b.id, i + 1)],
                    ['⧉', 'Duplicar', () => duplicar(b)],
                    [b.oculto ? 'Mostrar' : 'Ocultar', b.oculto ? 'Mostrar sección' : 'Ocultar sección', () => ocultar(b)],
                    ['×', 'Eliminar', () => eliminar(b)],
                ];
                barra.append(arrastrar, ...comandos.map(([icono, nombre, accion]) => {
                    const control = boton(icono, accion);
                    control.title = control.ariaLabel = nombre;
                    return control;
                }));
                el.prepend(barra);
                el.before(boton('+ Agregar sección', () => abrirBiblioteca(i), 'btn btn-sm btn-outline-primary ed-insertar-lienzo'));
                el.addEventListener('dragover', e => e.preventDefault());
                el.addEventListener('drop', e => soltar(e, i));
            });
            vista.querySelector('.dv-contenido')?.append(
                boton('+ Agregar sección', () => abrirBiblioteca(), 'btn btn-sm btn-outline-primary ed-insertar-lienzo'),
            );
        }
        resaltar();
    });
    new ResizeObserver(ajustarMarco).observe(marco.parentElement);

    async function persistir(accion, extra = {}) {
        if (!permitido()) return;
        clearTimeout(autoguardado);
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
            ({publicado, pendientePublicar} = datos);
            mostrarPublicacion();
            estado(accion === 'publicar' ? 'Diseño publicado' : 'Borrador guardado');
            if (accion === 'guardar') pintarVersiones();
            else dibujar();
        } catch (error) { estado(error.message); }
        finally { ocupado = false; }
    }
    $('edGuardar').onclick = () => persistir('guardar');
    $('edPublicar').onclick = () => {
        if (confirm('¿Publicar este borrador para tus clientes?')) persistir('publicar', {confirmar: true});
    };
    $('edDeshacer').onclick = () => {
        if (!permitido() || !antes.length) return;
        despues.push(documento); documento = antes.pop(); marcarCambios(); dibujar();
    };
    $('edRehacer').onclick = () => {
        if (!permitido() || !despues.length) return;
        antes.push(documento); documento = despues.pop(); marcarCambios(); dibujar();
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
    $('edAgregarSeccion').onclick = () => abrirBiblioteca();
    $('edCerrarBiblioteca').onclick = () => biblioteca.close();
    mostrarPublicacion();
    $('edComponentes').replaceChildren(...Object.entries(inicial.componentes).map(([tipo, nombre]) => {
        const el = boton('', () => {
            agregar(tipo, posicionBiblioteca);
            biblioteca.close();
        }, 'btn btn-outline-secondary ed-bloque-miniatura');
        const miniatura = crear('span', '', 'ed-miniatura ed-miniatura--' + tipo);
        miniatura.setAttribute('aria-hidden', 'true');
        miniatura.append(crear('i'), crear('i'), crear('i'));
        el.append(miniatura, crear('strong', nombre));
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
        const ambitos = dispositivo() === 'escritorio'
            ? {global: 'Estilos globales', pagina: 'Secciones y textos de esta página'}
            : {global: 'Estilos globales'};
        if (bloque()) ambitos.bloque = inicial.componentes[bloque().tipo] + ' · ' + dispositivo();
        opciones($('edAlcance'), ambitos, bloque() ? 'bloque' : ('pagina' in ambitos ? 'pagina' : 'global'));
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

(() => {
    'use strict';
    const $ = id => document.getElementById(id);
    const config = $('var-inicial');
    if (!config) return;
    const inicial = JSON.parse(config.textContent);
    const filas = inicial.filas.filter(f => f && typeof f === 'object' && f.atributos && typeof f.atributos === 'object');
    const tipos = inicial.caracteristicas;
    const opciones = new Map();
    const campo = $('varCaracteristica');
    const aviso = mensaje => { $('varEstado').textContent = mensaje; };
    const ruta = $('varEditar').dataset.url;
    const modTienda = $('varEditar').dataset.tienda === '1';
    const form = $('productoForm');
    const control = $('varJson');
    control.disabled = false;
    Object.entries(tipos).forEach(([id, nombre]) => campo.add(new Option(nombre, id)));
    campo.add(new Option('Característica personalizada', 'personalizada'));

    const comunes = {
        color: ['Negro', 'Blanco', 'Azul', 'Rojo', 'Gris', 'Verde'],
        talla: ['XS', 'S', 'M', 'L', 'XL', 'XXL', '36', '38', '40'],
        capacidad: ['64 GB', '128 GB', '256 GB', '512 GB', '1 TB'],
        unidad_medida: inicial.unidades,
    };
    function sugerir() {
        const clave = campo.value;
        const valores = [
            ...filas.map(f => f.atributos[clave]).filter(Boolean),
            ...(opciones.get(clave) || []), ...(comunes[clave] || []),
        ];
        $('varSugerencias').replaceChildren(...[...new Set(valores)].map(valor => {
            const opcion = document.createElement('option');
            opcion.value = String(valor);
            return opcion;
        }));
    }
    campo.addEventListener('change', sugerir);

    function serializar() { control.value = JSON.stringify(filas); }
    function node(tag, texto, clase) {
        const n = document.createElement(tag);
        if (texto) n.textContent = texto;
        if (clase) n.className = clase;
        return n;
    }
    function boton(texto, accion) {
        const b = node('button', texto, 'btn btn-sm btn-outline-secondary');
        b.type = 'button';
        b.addEventListener('click', accion);
        return b;
    }
    function titulo(key) { return tipos[key] || key.replace(/^personalizada:/, ''); }
    function huella(atributos) {
        return JSON.stringify(Object.entries(atributos).sort(([a], [b]) => a.localeCompare(b))
            .map(([k, v]) => [k, String(v).trim().toLocaleLowerCase()]));
    }
    function ajustarSKU() {
        const principal = ($('id_codigo')?.value || 'VAR').trim().toUpperCase() || 'VAR';
        let consecutivo = 1;
        while (filas.some(f => String(f.codigo).toUpperCase() === principal.slice(0, 36) + '-' + consecutivo)) consecutivo++;
        return principal.slice(0, 36) + '-' + consecutivo;
    }
    function nueva(atributos) {
        return {
            atributos, codigo: ajustarSKU(), barras: '', precio: '0.00', costo: '0.00', stock: '0',
            activo: true, visible: false,
        };
    }
    function pintarOpciones() {
        $('varOpciones').replaceChildren(...Array.from(opciones.entries(), ([k, v]) => {
            const li = node('li', '', 'list-group-item d-flex flex-wrap gap-2 justify-content-between align-items-center px-0 small');
            li.append(node('span', titulo(k) + ': ' + v.join(', ')), boton('Quitar', () => {
                opciones.delete(k); pintarOpciones();
            }));
            return li;
        }));
    }
    function input(row, key, label, numeric = false) {
        const el = node('input', '', 'form-control form-control-sm');
        el.type = numeric ? 'number' : 'text';
        el.ariaLabel = label;
        el.style.minWidth = numeric ? '6rem' : '7rem';
        el.value = row[key] ?? '';
        if (numeric) { el.min = '0'; el.step = key === 'stock' ? '.001' : '.01'; }
        el.addEventListener('input', () => { row[key] = el.value; serializar(); });
        return el;
    }
    function pintar() {
        $('varFilas').replaceChildren(...filas.map((fila, idx) => {
            const tr = node('tr');
            const detalle = node('td');
            for (const [clave, val] of Object.entries(fila.atributos)) {
                const etiqueta = node('label', titulo(clave), 'd-block text-muted');
                const campoValor = input(fila.atributos, clave, titulo(clave));
                campoValor.value = val;
                etiqueta.append(campoValor);
                detalle.append(etiqueta);
            }
            tr.append(detalle);
            for (const [k, tituloCampo] of [['codigo', 'SKU'], ['barras', 'Código de barras'], ['precio', 'Precio'], ['costo', 'Costo'], ['stock', 'Existencias']]) {
                const td = node('td');
                const el = input(fila, k, tituloCampo, ['precio', 'costo', 'stock'].includes(k));
                if (fila.id && k === 'stock') {
                    el.readOnly = true;
                    el.title = 'Para modificar existencias usa los ajustes o la ficha del SKU';
                }
                td.append(el); tr.append(td);
            }
            const estado = node('td');
            const activo = node('select', '', 'form-select form-select-sm');
            activo.add(new Option('Activa', 'true'));
            activo.add(new Option('Archivada', 'false'));
            activo.value = String(fila.activo !== false);
            activo.ariaLabel = 'Estado de referencia';
            activo.addEventListener('change', () => { fila.activo = activo.value === 'true'; serializar(); });
            estado.append(activo);
            if (modTienda) {
                const etiqueta = node('label', '', 'small mt-1');
                const mostrar = node('input');
                mostrar.type = 'checkbox'; mostrar.checked = fila.visible === true;
                mostrar.addEventListener('change', () => { fila.visible = mostrar.checked; serializar(); });
                etiqueta.append(mostrar, ' Publicar'); estado.append(etiqueta);
            }
            const acciones = node('td');
            if (fila.id) {
                if (Number.isSafeInteger(fila.id) && fila.id > 0) {
                    const ver = node('a', 'Editar SKU', 'btn btn-sm btn-outline-secondary text-nowrap');
                    ver.href = ruta.replace('/0/editar/', '/' + fila.id + '/editar/');
                    ver.target = '_blank'; ver.rel = 'noopener'; acciones.append(ver);
                }
            } else {
                acciones.append(boton('Quitar', () => { filas.splice(idx, 1); pintar(); }));
            }
            tr.append(estado, acciones);
            return tr;
        }));
        serializar();
        sugerir();
    }
    $('varUsar').addEventListener('click', () => {
        let clave = campo.value;
        if (clave === 'personalizada') {
            const nombre = prompt('Nombre de la característica')?.trim().toLowerCase();
            if (!nombre) return;
            if (!/^[\p{L}\p{N}_ -]{1,40}$/u.test(nombre)) return aviso('Usa un nombre de hasta 40 caracteres.');
            clave += ':' + nombre;
        }
        const opcionesTexto = $('varValores').value.split(',').map(v => v.trim()).filter(Boolean);
        const valores = [...new Map(opcionesTexto.map(v => [v.toLocaleLowerCase(), v])).values()];
        if (!valores.length || valores.some(v => v.length > 80)) return aviso('Ingresa opciones de hasta 80 caracteres.');
        if (!opciones.has(clave) && opciones.size >= 12) return aviso('Se admiten hasta 12 características.');
        opciones.set(clave, valores); $('varValores').value = ''; aviso(''); pintarOpciones();
    });
    $('varGenerar').addEventListener('click', () => {
        if (!opciones.size) return aviso('Elige al menos una característica con sus opciones.');
        let total = 1;
        for (const valores of opciones.values()) total *= valores.length;
        if (total > inicial.limite) return aviso('Reduce las opciones. Se admiten hasta ' + inicial.limite + ' combinaciones.');
        let combinaciones = [{}];
        for (const [clave, valores] of opciones) {
            combinaciones = combinaciones.flatMap(base => valores.map(valor => ({...base, [clave]: valor})));
        }
        const existentes = new Set(filas.map(f => huella(f.atributos)));
        const nuevas = combinaciones.filter(c => !existentes.has(huella(c)));
        if (filas.length + nuevas.length > inicial.limite) return aviso('El producto superaría el límite de referencias.');
        nuevas.forEach(c => filas.push(nueva(c)));
        aviso(nuevas.length + ' combinaciones agregadas.'); pintar();
    });
    $('varManual').addEventListener('click', () => {
        if (!opciones.size) return aviso('Elige las características de la combinación.');
        if (filas.length >= inicial.limite) return aviso('Se alcanzó el límite de referencias.');
        filas.push(nueva(Object.fromEntries(Array.from(opciones, ([clave, valores]) => [clave, valores[0]]))));
        pintar();
    });
    form.addEventListener('submit', serializar);
    pintar();
})();

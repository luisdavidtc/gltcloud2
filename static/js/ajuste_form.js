/* Formulario de Ajustes de inventario: búsqueda de producto, ayuda por tipo
   y vista previa del stock resultante. El servidor valida todo de nuevo. */
(function () {
    'use strict';
    var $ = function (id) { return document.getElementById(id); };
    var buscar = $('ajBuscar'), res = $('ajResultados'), pid = $('ajProductoId'), sel = $('ajSeleccion');
    var tipo = $('ajTipo'), cant = $('ajCantidad'), costoBox = $('ajCostoBox'), costo = $('ajCosto');
    var vista = $('ajVista'), motivo = $('ajMotivo'), obsReq = $('ajObsReq'), label = $('ajCantidadLabel');
    var actual = null, timer = null, bodegaSel = $('ajBodega');
    function stockBase() {
        if (bodegaSel && actual && actual.por_bodega) return actual.por_bodega[bodegaSel.value] || 0;
        return actual ? (bodegaSel ? 0 : actual.stock) : 0;
    }
    var AYUDA = {
        entrada: 'Ingresa mercancía con costo: recalcula el costo promedio.',
        salida: 'Egresa mercancía (daño, uso interno, devolución a proveedor…).',
        aumento: 'Suma unidades sin cambiar el costo.',
        disminucion: 'Resta unidades sin cambiar el costo.',
        correccion: 'Deja el stock exactamente en la cantidad real que indiques.'
    };

    function esc(t) { var d = document.createElement('div'); d.textContent = t; return d.innerHTML; }

    function elegir(p) {
        actual = p; pid.value = p.id; res.style.display = 'none'; buscar.value = '';
        if (cant) cant.step = p.unidad_medida && p.unidad_medida !== 'UND' ? '0.001' : '1';
        sel.innerHTML = 'Producto: <strong>' + esc(p.nombre) + '</strong> (' + esc(p.codigo) + ') · stock total <strong>' + p.stock + '</strong>';
        if (costo && !costo.value) costo.value = p.costo;
        previa();
    }

    function previa() {
        var t = tipo.value, n = parseFloat(cant.value);
        label.textContent = t === 'correccion' ? 'Stock real (contado)' : 'Cantidad';
        costoBox.style.display = t === 'entrada' ? '' : 'none';
        $('ajTipoAyuda').textContent = AYUDA[t] || '';
        if (!actual || !t || isNaN(n)) { vista.style.display = 'none'; return; }
        var base = stockBase();
        var nuevo = (t === 'entrada' || t === 'aumento') ? base + n
                  : (t === 'correccion') ? n : base - n;
        vista.style.display = '';
        vista.innerHTML = 'Stock' + (bodegaSel ? ' en la bodega' : '') + ': ' + base + ' → <strong>' + nuevo + '</strong>' +
            (nuevo < 0 ? ' <span class="text-danger">(no alcanza el stock)</span>' : '');
    }

    buscar.addEventListener('input', function () {
        clearTimeout(timer);
        timer = setTimeout(function () {
            fetch(buscar.dataset.url + '?q=' + encodeURIComponent(buscar.value.trim()), { credentials: 'same-origin' })
                .then(function (r) { return r.json(); })
                .then(function (d) {
                    res.innerHTML = '';
                    d.resultados.forEach(function (p) {
                        var a = document.createElement('button');
                        a.type = 'button'; a.className = 'list-group-item list-group-item-action small';
                        a.innerHTML = esc(p.nombre) + ' <span class="text-muted">· ' + esc(p.codigo) + ' · stock ' + p.stock + '</span>';
                        a.addEventListener('click', function () { elegir(p); });
                        res.appendChild(a);
                    });
                    res.style.display = d.resultados.length ? '' : 'none';
                });
        }, 200);
    });
    document.addEventListener('click', function (e) { if (!res.contains(e.target) && e.target !== buscar) res.style.display = 'none'; });
    tipo.addEventListener('change', previa);
    if (bodegaSel) bodegaSel.addEventListener('change', previa);
    cant.addEventListener('input', previa);
    motivo.addEventListener('change', function () {
        obsReq.textContent = motivo.value === 'otro' ? '(obligatorias con el motivo "Otro")' : '';
    });
    $('ajusteForm').addEventListener('submit', function () {
        var b = $('ajGuardar'); setTimeout(function () { b.disabled = true; }, 0);
    });
    if (pid.value) {
        fetch(buscar.dataset.url + '?id=' + encodeURIComponent(pid.value), { credentials: 'same-origin' }).then(function (r) { return r.json(); }).then(function (d) {
            var p = d.resultados.filter(function (x) { return String(x.id) === pid.value; })[0];
            if (p) elegir(p);
        });
    }
    previa();
})();

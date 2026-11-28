/* Bodegas: buscador de producto compartido por "Asignar producto" (detalle)
   y "Trasladar entre bodegas", con vista previa del stock por bodega.
   El servidor valida todo de nuevo. */
(function () {
    'use strict';
    var $ = function (id) { return document.getElementById(id); };
    var buscar = $('bgBuscar'), res = $('bgResultados'), pid = $('bgProductoId'), sel = $('bgSeleccion');
    if (!buscar) return;
    var origen = $('bgOrigen'), destino = $('bgDestino'), cant = $('bgCantidad'), vista = $('bgVista');
    var asignar = $('bgAsignar'), actual = null, timer = null;

    function esc(t) { var d = document.createElement('div'); d.textContent = t; return d.innerHTML; }

    function previa() {
        if (!vista || !actual) return;
        var o = origen.value, d = destino.value, n = parseFloat(cant.value);
        var so = (actual.por_bodega && actual.por_bodega[o]) || 0;
        var sd = (actual.por_bodega && actual.por_bodega[d]) || 0;
        vista.style.display = '';
        var html = 'En la bodega de origen hay <strong>' + so + '</strong> unidad(es)';
        if (d) html += '; en la de destino hay <strong>' + sd + '</strong>';
        if (!isNaN(n) && n > so) html += ' <span class="text-danger">(no alcanza el stock de origen)</span>';
        vista.innerHTML = html + '.';
    }

    function elegir(p) {
        actual = p; pid.value = p.id; res.style.display = 'none'; buscar.value = '';
        if (cant) {
            cant.step = p.unidad_medida && p.unidad_medida !== 'UND' ? '0.001' : '1';
            cant.min = cant.step;
        }
        sel.innerHTML = 'Producto: <strong>' + esc(p.nombre) + '</strong> (' + esc(p.codigo) + ') · stock total <strong>' + p.stock + '</strong>';
        if (asignar) asignar.disabled = false;
        previa();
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
    [origen, destino, cant].forEach(function (el) { if (el) { el.addEventListener('change', previa); el.addEventListener('input', previa); } });
    var form = $('trasladoForm');
    if (form) form.addEventListener('submit', function () { var b = $('bgGuardar'); setTimeout(function () { b.disabled = true; }, 0); });
    if (pid && pid.value) {
        fetch(buscar.dataset.url + '?id=' + encodeURIComponent(pid.value), { credentials: 'same-origin' })
            .then(function (r) { return r.json(); })
            .then(function (d) { if (d.resultados[0]) elegir(d.resultados[0]); });
    }
})();

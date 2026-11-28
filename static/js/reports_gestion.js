(() => {
    'use strict';
    const periodo = document.getElementById('id_periodo');
    const hasta = document.getElementById('id_hasta');
    function ajustarFechas() {
        hasta.disabled = periodo.value !== 'rango';
        hasta.required = !hasta.disabled;
    }
    periodo.addEventListener('change', ajustarFechas);
    ajustarFechas();

    const origen = document.getElementById('datosGraficasGestion');
    if (!origen || !window.Chart) return;
    const datos = JSON.parse(origen.textContent);
    const simbolo = document.getElementById('graficasGestion').dataset.moneda;
    const numero = new Intl.NumberFormat('es-CO', { maximumFractionDigits: 2 });
    const dinero = valor => simbolo + ' ' + numero.format(valor);
    const texto = getComputedStyle(document.body).color;
    const tendencia = document.getElementById('graficaTendencia');
    if (tendencia) {
        new Chart(tendencia, {
            type: 'line',
            data: {
                labels: datos.tendencia.map(fila => fila.fecha.split('-').reverse().join('/')),
                datasets: [
                    ['Facturación neta', 'ventas', '#0d9488'],
                    ['Cobros netos', 'cobros', '#2563eb'],
                    ['Utilidad bruta', 'utilidad', '#b45309'],
                ].map(([label, clave, color]) => ({
                    label, data: datos.tendencia.map(fila => fila[clave] || 0),
                    borderColor: color, backgroundColor: color, pointRadius: 3, tension: .25,
                })),
            },
            options: {
                maintainAspectRatio: false,
                color: texto,
                interaction: { mode: 'index', intersect: false },
                plugins: {
                    legend: { position: 'bottom' },
                    tooltip: { callbacks: { label: item => item.dataset.label + ' · ' + dinero(item.parsed.y) } },
                },
                scales: { y: { ticks: { callback: dinero } } },
            },
        });
    }

    const metodos = document.getElementById('graficaMetodos');
    if (metodos) {
        new Chart(metodos, {
            type: 'bar',
            data: {
                labels: datos.metodos.map(fila => fila.nombre),
                datasets: [{ label: 'Cobros netos', data: datos.metodos.map(fila => fila.total), backgroundColor: '#0d9488' }],
            },
            options: {
                indexAxis: 'y',
                maintainAspectRatio: false,
                color: texto,
                plugins: {
                    legend: { display: false },
                    tooltip: { callbacks: { label: item => dinero(item.parsed.x) } },
                },
                scales: { x: { ticks: { callback: dinero } } },
            },
        });
    }
})();

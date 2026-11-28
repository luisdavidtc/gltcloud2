(() => {
    const origen = document.getElementById('comprasGraficasDatos');
    if (!origen || !window.Chart) return;
    const datos = JSON.parse(origen.textContent);
    const formato = new Intl.NumberFormat('es-CO', { maximumFractionDigits: 2 });
    for (const [id, filas, horizontal] of [
        ['comprasGraficaMes', datos.meses, false],
        ['comprasGraficaProveedor', datos.proveedores, true],
    ]) {
        const eje = horizontal ? 'x' : 'y';
        new Chart(document.getElementById(id), {
            type: horizontal ? 'bar' : 'line',
            data: {
                labels: filas.map(fila => fila[0]),
                datasets: [{ label: 'Compras', data: filas.map(fila => fila[1]), borderColor: '#0d9488', backgroundColor: '#0d9488' }],
            },
            options: {
                maintainAspectRatio: false,
                indexAxis: horizontal ? 'y' : 'x',
                plugins: { legend: { display: false }, tooltip: { callbacks: { label: punto => '$ ' + formato.format(punto.parsed[eje]) } } },
                scales: { [eje]: { beginAtZero: true, ticks: { callback: valor => '$ ' + formato.format(valor) } } },
            },
        });
    }
})();

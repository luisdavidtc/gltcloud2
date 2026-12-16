(() => {
    const indicadores = document.getElementById('dashboard-indicadores');
    if (!indicadores) return;

    function dibujarGrafico() {
        const canvas = indicadores.querySelector('#dash-chart');
        const datos = indicadores.querySelector('#dash-chart-data');
        if (!canvas || !datos || typeof window.Chart !== 'function' || window.Chart.getChart(canvas)) return;

        const series = JSON.parse(datos.textContent);
        const estilo = getComputedStyle(canvas);
        const acento = estilo.getPropertyValue('--erp-brand-accent').trim() || estilo.color;
        const advertencia = estilo.getPropertyValue('--erp-warning').trim() || estilo.color;
        const moneda = new Intl.NumberFormat('es-CO', { maximumFractionDigits: 2 });
        const conjuntos = [{
            label: 'Ventas', data: series.ventas, borderColor: acento, backgroundColor: acento,
        }];
        if (series.utilidad) {
            conjuntos.push({
                label: 'Utilidad', data: series.utilidad, borderColor: advertencia,
                backgroundColor: advertencia, borderDash: [5, 4],
            });
        }
        canvas.parentElement.hidden = false;
        new window.Chart(canvas, {
            type: 'line',
            data: { labels: series.labels, datasets: conjuntos },
            options: {
                animation: false,
                maintainAspectRatio: false,
                interaction: { mode: 'index', intersect: false },
                plugins: {
                    legend: { labels: { color: estilo.color } },
                    tooltip: { callbacks: { label: ({ dataset, parsed }) => dataset.label + ' $' + moneda.format(parsed.y) } },
                },
                scales: {
                    x: { grid: { display: false }, ticks: { color: estilo.color, maxTicksLimit: 8 } },
                    y: {
                        grid: { color: estilo.getPropertyValue('--erp-border').trim() },
                        ticks: { color: estilo.color, callback: valor => '$' + moneda.format(valor) },
                    },
                },
            },
        });
        indicadores.querySelector('.dash-data').open = false;
    }

    document.getElementById('dashboard-chart-library')?.addEventListener('load', dibujarGrafico);

    if (!indicadores.hasAttribute('data-cargar')) {
        dibujarGrafico();
        return;
    }

    const destino = new URL(window.location.href);
    destino.searchParams.set('fragmento', '1');
    const abortar = new AbortController();
    const espera = window.setTimeout(() => abortar.abort(), 10000);
    fetch(destino, { cache: 'no-store', signal: abortar.signal }).then(respuesta => {
        if (!respuesta.ok || respuesta.redirected) throw new Error('Indicadores no disponibles');
        return respuesta.text();
    }).then(fragmento => {
        indicadores.innerHTML = fragmento;
        dibujarGrafico();
    }).catch(() => {
        indicadores.querySelector('.dash-cards')?.remove();
        const aviso = indicadores.querySelector('[role="status"]');
        if (aviso) {
            aviso.classList.remove('visually-hidden');
            aviso.textContent = 'Los indicadores tardaron en cargar. Puedes abrirlos desde el enlace.';
        }
    }).finally(() => {
        window.clearTimeout(espera);
        indicadores.removeAttribute('aria-busy');
    });
})();

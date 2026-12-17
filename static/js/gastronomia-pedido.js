(() => {
  const iniciar = () => {
    const pagina = document.querySelector('[data-gastro-pedido]');
    if (!pagina) return;

    const busqueda = pagina.querySelector('[data-menu-search]');
    const tarjetas = [...pagina.querySelectorAll('[data-menu-product]')];
    const chips = [...pagina.querySelectorAll('[data-category-filter]')];
    const sinResultados = pagina.querySelector('[data-no-results]');
    let categoriaActual = 'all';

    const normalizar = (valor) => valor.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase();
    const filtrar = () => {
      const consulta = normalizar(busqueda?.value.trim() || '');
      let visibles = 0;
      tarjetas.forEach((tarjeta) => {
        const coincideNombre = normalizar(tarjeta.dataset.name || '').includes(consulta);
        const coincideCategoria = categoriaActual === 'all' || tarjeta.dataset.category === categoriaActual;
        tarjeta.hidden = !(coincideNombre && coincideCategoria);
        if (!tarjeta.hidden) visibles += 1;
      });
      if (sinResultados) sinResultados.hidden = visibles > 0 || tarjetas.length === 0;
    };

    busqueda?.addEventListener('input', filtrar);
    chips.forEach((chip) => chip.addEventListener('click', () => {
      categoriaActual = chip.dataset.categoryFilter || 'all';
      chips.forEach((otro) => {
        const activo = otro === chip;
        otro.classList.toggle('is-active', activo);
        otro.setAttribute('aria-pressed', String(activo));
      });
      filtrar();
    }));
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar, { once: true });
  else iniciar();
})();

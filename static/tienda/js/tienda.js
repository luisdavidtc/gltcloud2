/* Tienda online: galería de producto, vista ampliada y animaciones de aparición.
   JavaScript sin librerías. Sin JS la primera foto se ve y todo el contenido sigue accesible. */
(function () {
    'use strict';
    function ocultarFotoFallida(foto) {
        foto.classList.add('tv-foto-fallida');
    }

    document.addEventListener('error', function (e) {
        if (e.target.matches?.('[data-foto-producto]')) ocultarFotoFallida(e.target);
    }, true);
    document.querySelectorAll('[data-foto-producto]').forEach(function (foto) {
        if (foto.complete && !foto.naturalWidth) ocultarFotoFallida(foto);
    });

    var reducir = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var lb = document.querySelector('[data-lightbox]');
    var activa = null;   // galería que controla la vista ampliada

    function mostrarEnLb() {
        if (!lb || !activa) return;
        var img = activa.slides[activa.i()].querySelector('img');
        if (!img || img.classList.contains('tv-foto-fallida')) {
            if (lb.open) lb.close();
            return;
        }
        var destino = lb.querySelector('img');
        destino.src = img.currentSrc || img.src;
        destino.alt = img.alt;
    }

    document.querySelectorAll('[data-galeria]').forEach(function (g) {
        var slides = [].slice.call(g.querySelectorAll('.tv-galeria__slide'));
        var miniaturas = [].slice.call(g.querySelectorAll('[data-ir]'));
        var contador = g.querySelector('[data-contador]');
        var vista = g.querySelector('.tv-galeria__vista');
        var n = slides.length, idx = 0, suprimirClick = false;

        function ir(k) {
            idx = (k + n) % n;
            slides.forEach(function (s, j) { s.classList.toggle('is-activa', j === idx); });
            miniaturas.forEach(function (t, j) {
                if (j === idx) {
                    t.setAttribute('aria-current', 'true');
                    t.scrollIntoView({ block: 'nearest', inline: 'center', behavior: reducir ? 'auto' : 'smooth' });
                } else { t.removeAttribute('aria-current'); }
            });
            if (contador) contador.textContent = (idx + 1) + ' / ' + n;
            if (lb && lb.open && activa && activa.slides === slides) mostrarEnLb();
        }
        function ampliar() {
            if (!lb || !slides[idx].querySelector('img:not(.tv-foto-fallida)')) return;
            activa = { slides: slides, i: function () { return idx; }, ir: ir };
            mostrarEnLb();
            lb.showModal();
        }

        g.addEventListener('click', function (e) {
            if (suprimirClick) { suprimirClick = false; return; }
            var b = e.target.closest('[data-dir]');
            if (b) { ir(idx + parseInt(b.getAttribute('data-dir'), 10)); return; }
            b = e.target.closest('[data-ir]');
            if (b) { ir(parseInt(b.getAttribute('data-ir'), 10)); return; }
            if (e.target.closest('[data-ampliar]') || (e.target.closest('.tv-galeria__vista') && !e.target.closest('button'))) ampliar();
        });
        vista.addEventListener('keydown', function (e) {
            if (e.key === 'ArrowLeft') { ir(idx - 1); e.preventDefault(); }
            else if (e.key === 'ArrowRight') { ir(idx + 1); e.preventDefault(); }
            else if ((e.key === 'Enter' || e.key === ' ') && e.target === vista) { ampliar(); e.preventDefault(); }
        });
        // Deslizar con el dedo
        var x0 = null;
        vista.addEventListener('pointerdown', function (e) { if (e.pointerType !== 'mouse') x0 = e.clientX; });
        vista.addEventListener('pointerup', function (e) {
            if (x0 === null) return;
            var dx = e.clientX - x0; x0 = null;
            if (Math.abs(dx) > 40 && n > 1) { suprimirClick = true; ir(idx + (dx < 0 ? 1 : -1)); }
        });
        // El zoom con el mouse sigue al puntero (CSS usa --zx/--zy)
        vista.addEventListener('mousemove', function (e) {
            var r = vista.getBoundingClientRect();
            vista.style.setProperty('--zx', ((e.clientX - r.left) / r.width * 100) + '%');
            vista.style.setProperty('--zy', ((e.clientY - r.top) / r.height * 100) + '%');
        });
    });

    if (lb) {
        lb.addEventListener('click', function (e) {
            if (e.target === lb || e.target.closest('[data-cerrar]')) { lb.close(); return; }
            var b = e.target.closest('[data-lb-dir]');
            if (b && activa) activa.ir(activa.i() + parseInt(b.getAttribute('data-lb-dir'), 10));
        });
        lb.addEventListener('keydown', function (e) {
            if (!activa) return;
            if (e.key === 'ArrowLeft') activa.ir(activa.i() - 1);
            else if (e.key === 'ArrowRight') activa.ir(activa.i() + 1);
        });
    }

    // Aparición suave de los bloques al hacer scroll
    if ('IntersectionObserver' in window && !reducir) {
        var objetivos = document.querySelectorAll('.tv-bloque, .tv-beneficios, .tv-cta, .tv-promos, .tv-dobles, .tv-ficha__info, .tv-resumen, .tv-lineas');
        var io = new IntersectionObserver(function (entradas) {
            entradas.forEach(function (en) {
                if (en.isIntersecting) { en.target.classList.add('is-visible'); io.unobserve(en.target); }
            });
        }, { rootMargin: '0px 0px -6% 0px', threshold: 0.04 });
        objetivos.forEach(function (el) { el.setAttribute('data-reveal', ''); io.observe(el); });
    }
})();

(() => {
    'use strict';
    const form = document.getElementById('firmaServicio');
    const lienzo = document.getElementById('firmaLienzo');
    const contexto = lienzo.getContext('2d');
    const error = document.getElementById('firmaError');
    let puntero = null;
    let ultimo = null;
    let firmado = false;

    contexto.lineWidth = 4;
    contexto.lineCap = contexto.lineJoin = 'round';

    function punto(evento) {
        const caja = lienzo.getBoundingClientRect();
        return [
            (evento.clientX - caja.left - lienzo.clientLeft) * lienzo.width / lienzo.clientWidth,
            (evento.clientY - caja.top - lienzo.clientTop) * lienzo.height / lienzo.clientHeight,
        ];
    }

    lienzo.addEventListener('pointerdown', evento => {
        if (puntero !== null || evento.button !== 0) return;
        puntero = evento.pointerId;
        ultimo = punto(evento);
        lienzo.setPointerCapture(puntero);
    });
    lienzo.addEventListener('pointermove', evento => {
        if (evento.pointerId !== puntero) return;
        const siguiente = punto(evento);
        if (siguiente[0] === ultimo[0] && siguiente[1] === ultimo[1]) return;
        contexto.beginPath();
        contexto.moveTo(...ultimo);
        contexto.lineTo(...siguiente);
        contexto.stroke();
        ultimo = siguiente;
        firmado = true;
        error.textContent = '';
    });
    lienzo.addEventListener('lostpointercapture', evento => {
        if (evento.pointerId === puntero) puntero = null;
    });
    document.getElementById('firmaLimpiar').addEventListener('click', () => {
        contexto.clearRect(0, 0, lienzo.width, lienzo.height);
        firmado = false;
        error.textContent = '';
    });
    form.addEventListener('submit', evento => {
        if (!firmado) {
            evento.preventDefault();
            error.textContent = 'Dibuja tu firma en el recuadro.';
            return;
        }
        document.getElementById('firmaDatos').value = lienzo.toDataURL('image/png');
    });
})();

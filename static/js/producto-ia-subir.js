(() => {
    const formulario = document.getElementById('producto-ia-subir');
    if (!formulario) return;

    const estado = document.getElementById('ia-subida-estado');
    const boton = formulario.querySelector('button[type="submit"]');
    const csrf = formulario.elements.csrfmiddlewaretoken.value;
    const bloqueMaximo = 2 * 1024 * 1024;
    const archivoMaximo = 8 * 1024 * 1024;

    async function enviar(url, cuerpo) {
        const respuesta = await fetch(url, {
            method: 'POST',
            headers: {'X-CSRFToken': csrf, Accept: 'application/json'},
            body: cuerpo,
        });
        if (!respuesta.headers.get('Content-Type')?.includes('application/json')) {
            throw new Error('No se pudo iniciar o completar la subida. Recarga la página e inténtalo de nuevo.');
        }
        const datos = await respuesta.json();
        if (!respuesta.ok) throw new Error(datos.error || 'No se pudo completar la subida.');
        return datos;
    }

    formulario.addEventListener('submit', async (evento) => {
        evento.preventDefault();
        if (boton.disabled) return;
        const fotos = Array.from(document.getElementById('ia-fotos').files);
        if (!fotos.length || fotos.length > 5 || fotos.some(foto => foto.size < 1 || foto.size > archivoMaximo)) {
            estado.textContent = 'Selecciona entre 1 y 5 fotos de hasta 8 MB cada una.';
            estado.classList.add('text-danger');
            return;
        }
        boton.disabled = true;
        estado.classList.remove('text-danger');
        estado.textContent = 'Preparando la subida…';
        try {
            const borrador = await enviar(formulario.action, new FormData(formulario));
            for (const [indice, foto] of fotos.entries()) {
                estado.textContent = `Subiendo foto ${indice + 1} de ${fotos.length}…`;
                for (let offset = 0; offset < foto.size; offset += bloqueMaximo) {
                    const cuerpo = new FormData();
                    cuerpo.set('indice', indice);
                    cuerpo.set('offset', offset);
                    cuerpo.set('total', foto.size);
                    cuerpo.set('bloque', foto.slice(offset, offset + bloqueMaximo), 'bloque.bin');
                    await enviar(borrador.subir, cuerpo);
                }
            }
            estado.textContent = 'Analizando fotos…';
            const siguiente = document.createElement('form');
            siguiente.method = 'post';
            siguiente.action = borrador.revision;
            for (const [nombre, valor] of Object.entries({csrfmiddlewaretoken: csrf, accion: 'analizar'})) {
                const campo = document.createElement('input');
                campo.type = 'hidden';
                campo.name = nombre;
                campo.value = valor;
                siguiente.append(campo);
            }
            document.body.append(siguiente);
            siguiente.submit();
        } catch (error) {
            estado.textContent = error.message;
            estado.classList.add('text-danger');
            boton.disabled = false;
        }
    });
})();

(() => {
    const dialogo = document.getElementById('posCamara');
    if (!dialogo) return;
    const video = dialogo.querySelector('video');
    const estado = dialogo.querySelector('p');
    let captura, decodificador, animacion, sesion, biblioteca;

    function cerrarCamara() {
        if (!sesion) return;
        sesion = null;
        cancelAnimationFrame(animacion);
        decodificador?.stop();
        captura?.getTracks().forEach(track => track.stop());
        video.srcObject = null;
        captura = decodificador = null;
        if (dialogo.open) dialogo.close();
    }

    function cargarZXing() {
        if (!biblioteca) biblioteca = new Promise((resolve, reject) => {
            const script = document.createElement('script');
            script.src = 'https://cdn.jsdelivr.net/npm/@zxing/browser@0.1.5/umd/zxing-browser.min.js';
            script.integrity = 'sha384-ylLhng89kD62+PVK1cjm4rAYg69zDlGrbbSfAE2Eb8Xqf8RoAQCMcRoUXZh7pAPC';
            script.crossOrigin = 'anonymous';
            script.onload = () => window.ZXingBrowser ? resolve(window.ZXingBrowser) : reject();
            script.onerror = reject;
            document.head.append(script);
        }).catch(error => {
            biblioteca = null;
            throw error;
        });
        return biblioteca;
    }

    window.posAbrirCamara = async function (boton, recibir) {
        if (sesion) return;
        if (!navigator.mediaDevices?.getUserMedia || !dialogo.showModal) {
            window.erpToast('La cámara requiere una conexión HTTPS y un navegador compatible.', 'warning');
            return;
        }
        const actual = {};
        sesion = actual;
        (boton.closest('.modal') || document.body).append(dialogo);
        estado.textContent = 'Apunta la cámara al código.';
        dialogo.showModal();
        const onCodigo = codigo => {
            if (sesion !== actual || !codigo) return;
            cerrarCamara();
            recibir(codigo);
        };
        try {
            const requeridos = ['code_128', 'code_39', 'ean_13', 'ean_8', 'upc_a', 'upc_e', 'itf', 'qr_code'];
            const soportados = window.BarcodeDetector
                ? await window.BarcodeDetector.getSupportedFormats().catch(() => []) : [];
            const restricciones = {video: {facingMode: {ideal: 'environment'}}, audio: false};
            if (sesion !== actual) return;
            if (requeridos.every(formato => soportados.includes(formato))) {
                const detector = new window.BarcodeDetector({formats: requeridos});
                const stream = await navigator.mediaDevices.getUserMedia(restricciones);
                if (sesion !== actual) {
                    stream.getTracks().forEach(track => track.stop());
                    return;
                }
                captura = stream;
                video.srcObject = stream;
                await video.play();
                const leer = async () => {
                    if (sesion !== actual) return;
                    try {
                        const codigos = await detector.detect(video);
                        if (codigos.length === 1) onCodigo(codigos[0].rawValue);
                    } catch {
                        // Las primeras imágenes del vídeo pueden estar vacías.
                    }
                    if (sesion === actual) animacion = requestAnimationFrame(leer);
                };
                animacion = requestAnimationFrame(leer);
            } else {
                const zxing = await cargarZXing();
                if (sesion !== actual) return;
                const lector = new zxing.BrowserMultiFormatReader();
                const controles = await lector.decodeFromConstraints(restricciones, video, resultado => {
                    if (resultado) onCodigo(resultado.getText());
                });
                if (sesion === actual) decodificador = controles;
                else controles.stop();
            }
        } catch {
            if (sesion !== actual) return;
            cerrarCamara();
            window.erpToast('No se pudo abrir el escáner. Revisa el permiso de cámara o usa el lector de caja.', 'warning');
        }
    };
    document.getElementById('posCamaraCerrar').addEventListener('click', cerrarCamara);
    dialogo.addEventListener('cancel', evento => { evento.preventDefault(); cerrarCamara(); });
    window.addEventListener('pagehide', cerrarCamara);
})();

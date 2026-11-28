/* Insertar dentro de la IIFE de static/js/sale_form.js, JUSTO ANTES del cierre final })();
 * No cargar como script separado: necesita las funciones existentes de esa IIFE.
 * Ejecutar después de la inicialización normal/cliente de mostrador.
 */
const cotizacionInicial = document.getElementById('cotizacionInicial');
if (cotizacionInicial) {
  const datosCotizacion = JSON.parse(cotizacionInicial.textContent);
  seleccionarCliente(datosCotizacion.cliente);
  descPctInput.value = datosCotizacion.descuento;
  const observacionesInput = document.getElementById('id_observaciones');
  if (observacionesInput) observacionesInput.value = datosCotizacion.observaciones;
  for (const producto of datosCotizacion.productos) {
    agregarProducto(producto);
    const fila = Array.from(itemsBody.querySelectorAll('tr')).find(
      tr => tr.querySelector('.prod-id')?.value === String(producto.id)
    );
    if (fila) {
      fila.querySelector('.cantidad').value = producto.cantidad;
      recalcularFila(fila);
    }
  }
  recalcularTotales();
}

import React from 'react';
import '../css/ticket_pos.css';
import '../css/ticket_80mm.css';

const numero = new Intl.NumberFormat('es-CO', {maximumFractionDigits: 2});
const cantidad = new Intl.NumberFormat('es-CO', {maximumFractionDigits: 3});

function Seccion({titulo, estilo = '', children}) {
    return <section className={`ticket-pos__caja ${estilo}`}>
        <h2 className="ticket-pos__rotulo">{titulo}</h2>
        {children}
    </section>;
}

function Dato({etiqueta, valor, mono, estilo}) {
    if (valor == null || valor === '') return null;
    return <div className={estilo}>
        <dt>{etiqueta}</dt>
        <dd className={mono ? 'ticket-pos__mono' : undefined}>{valor}</dd>
    </div>;
}

/** fecha es la fecha local formateada. qrUrl y cufe corresponden al comprobante emitido. */
export function Ticket80mm({venta = {}, logoUrl = null}) {
    const {empresa = {}, cliente = {}, items = [], pagos = []} = venta;
    const importe = valor => valor == null ? undefined : `${empresa.simboloMoneda ?? '$'}${numero.format(valor)}`;
    return <article className="ticket-pos ticket-pos--80">
        <header className="ticket-pos__negocio">
            {logoUrl ? <img className="ticket-pos__logo" src={logoUrl} alt="" /> :
                <svg className="ticket-pos__tienda" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M2 7l2.4-3.2A2 2 0 0 1 6 3h12a2 2 0 0 1 1.6.8L22 7M4 13.5V21h16v-7.5M10 21v-5h4v5M2 7h20v4a2 2 0 0 1-4 0 2 2 0 0 1-4 0 2 2 0 0 1-4 0 2 2 0 0 1-4 0 2 2 0 0 1-4 0z" />
                </svg>}
            <h1>{empresa.nombreComercial || empresa.razonSocial}</h1>
            <p className="ticket-pos__tipo">{venta.cufe ? 'Factura electrónica de venta' : 'Remisión / Factura de venta'}</p>
        </header>
        <Seccion titulo="Datos del vendedor">
            <dl className="ticket-pos__cliente">
                <Dato etiqueta="NIT:" valor={empresa.nit} mono />
                <Dato etiqueta="Régimen:" valor={empresa.regimen} />
                <Dato etiqueta="Rep. legal:" valor={empresa.representanteLegal} />
                <Dato etiqueta="Dirección:" valor={empresa.direccion} />
                <Dato etiqueta="Tel:" valor={empresa.telefono} mono />
            </dl>
        </Seccion>
        <Seccion titulo="Datos de factura">
            <dl className="ticket-pos__datos">
                <Dato etiqueta="Factura:" valor={venta.referencia || venta.numero} mono />
                <Dato etiqueta="Fecha:" valor={venta.fecha} mono />
                <Dato etiqueta="Caja:" valor={venta.sesionCaja} mono />
                <Dato etiqueta="Cajero:" valor={venta.cajero} />
            </dl>
            {venta.estado === 'anulada' && <strong>ANULADA</strong>}
        </Seccion>
        <Seccion titulo="Información de cliente">
            <dl className="ticket-pos__cliente">
                <Dato etiqueta="Cliente:" valor={cliente.nombre || 'CLIENTE GENERAL'} />
                <Dato etiqueta="Documento:" valor={cliente.documento} mono />
                <Dato etiqueta="Vendedor:" valor={venta.vendedor} />
                <Dato etiqueta="Dirección:" valor={cliente.direccion} />
            </dl>
        </Seccion>
        <Seccion titulo="Detalle productos" estilo="ticket-pos__productos">
            <table className="ticket-pos__items" aria-label="Detalle productos">
                <colgroup>
                    <col className="ticket-pos__col-codigo" /><col className="ticket-pos__col-descripcion" />
                    <col className="ticket-pos__col-cantidad" /><col className="ticket-pos__col-unitario" /><col className="ticket-pos__col-total" />
                </colgroup>
                <thead><tr>{['Item', 'Descripción', 'Cant.', 'V. unit.', 'Total'].map(titulo => <th key={titulo} scope="col">{titulo}</th>)}</tr></thead>
                <tbody>{items.map((item, indice) => <tr key={item.id ?? indice}>
                    <td className="ticket-pos__codigo">{item.codigo}</td><td>{item.descripcion}</td>
                    <td className="ticket-pos__num">{cantidad.format(item.cantidad)}</td>
                    <td className="ticket-pos__num">{numero.format(item.precioUnitario)}</td>
                    <td className="ticket-pos__num">{numero.format(item.subtotal)}</td>
                </tr>)}</tbody>
            </table>
            <div className="ticket-pos__totales"><dl>
                <Dato etiqueta="Subtotal:" valor={importe(venta.subtotal)} />
                <Dato etiqueta="Descuento:" valor={venta.descuento ? importe(venta.descuento) : undefined} />
                <Dato etiqueta="IVA incluido:" valor={importe(venta.iva)} />
                <Dato etiqueta="TOTAL" valor={importe(venta.total)} estilo="ticket-pos__total" />
            </dl></div>
        </Seccion>
        <Seccion titulo="Forma de pago" estilo="ticket-pos__pagos">
            <dl>
                {pagos.map((pago, indice) => <React.Fragment key={pago.id ?? indice}>
                    <Dato etiqueta={pago.metodo} valor={importe(pago.valor)} />
                    <Dato etiqueta="Recibido:" valor={importe(pago.recibido)} />
                    <Dato etiqueta="Cambio:" valor={importe(pago.cambio)} />
                </React.Fragment>)}
                <Dato etiqueta="Total pagado:" valor={importe(venta.totalPagado)} estilo="ticket-pos__pago-total" />
                <Dato etiqueta="Saldo pendiente:" valor={venta.saldoPendiente ? importe(venta.saldoPendiente) : undefined} />
                <Dato etiqueta={venta.tipoPago || (venta.saldoPendiente ? 'Crédito:' : 'Contado:')} valor={venta.caja} />
                <Dato etiqueta="Comentarios:" valor={venta.comentarios} />
            </dl>
        </Seccion>
        <footer className="ticket-pos__pie">
            <div className="ticket-pos__terminos">
                {venta.qrUrl && <img className="ticket-pos__qr" src={venta.qrUrl} alt="QR del comprobante" />}
                <div>
                    {empresa.garantia && <p><strong>Términos de garantía:</strong> {empresa.garantia}</p>}
                    {empresa.notaLegal && <p>{empresa.notaLegal}</p>}
                    {empresa.whatsapp && <p><strong>PQR:</strong> WhatsApp {empresa.whatsapp}</p>}
                </div>
            </div>
            {venta.cufe && <p className="ticket-pos__cufe">CUFE: {venta.cufe}</p>}
            <p className="ticket-pos__gracias">{empresa.agradecimiento || 'Gracias por su compra — ¡Vuelve pronto!'}</p>
            <p className="ticket-pos__generado">Documento generado por el sistema{venta.fecha && ` | ${venta.fecha}`}</p>
        </footer>
    </article>;
}

export default Ticket80mm;

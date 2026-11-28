window.cantidadesInventario = {
    paso(unidad) {
        return unidad && unidad !== 'UND' ? '0.001' : '1';
    },
    configurar(campo, unidad) {
        campo.step = this.paso(unidad);
        campo.min = campo.step;
    },
    importeLinea(cantidad, precio, descuento) {
        const milesimas = BigInt(Math.round(cantidad * 1000));
        const precioCentavos = BigInt(Math.round(precio * 100));
        const descuentoCentavos = BigInt(Math.round(descuento * 100));
        const importe = milesimas * precioCentavos - descuentoCentavos * 1000n;
        if (importe <= 0n) return 0;
        const base = importe / 1000n;
        const resto = importe % 1000n;
        const redondear = resto > 500n || (resto === 500n && base % 2n === 1n);
        return Number(base + BigInt(redondear)) / 100;
    },
    mover(campo, direccion) {
        const paso = Number(campo.step) || 1;
        const cantidad = Number(campo.value) || 0;
        campo.value = Math.max(paso, Math.round((cantidad + direccion * paso) * 1000) / 1000);
    }
};

"""Validación de los convenios en las líneas de pago de venta."""


def datos_convenio(metodo, empresa, post, *, mixto):
    if not metodo.es_convenio:
        return {}
    if metodo.afecta_caja or metodo.tercero_convenio.empresa_id != empresa.pk:
        raise ValueError(f'Configuración de convenio inválida para {metodo.nombre}.')
    cuenta = metodo.cuenta_convenio
    if (not cuenta or cuenta.empresa_id != empresa.pk or not cuenta.activa
            or not cuenta.acepta_movimiento or cuenta.clase != '1'):
        raise ValueError(f'Revisa la cuenta puente de {metodo.nombre}.')
    if mixto and not metodo.admite_mixto:
        raise ValueError(f'{metodo.nombre} solo se puede usar como único medio de pago.')
    datos = {'tercero_convenio': metodo.tercero_convenio, 'cuenta_convenio': cuenta}
    for campo, exigido, limite in (
        ('autorizacion', metodo.exige_autorizacion, 80),
        ('voucher', metodo.exige_voucher, 80),
        ('beneficiario', metodo.exige_beneficiario, 30),
    ):
        valor = (post.get(f'pago_{campo}_{metodo.pk}') or '').strip()
        if exigido and not valor:
            raise ValueError(f'{metodo.nombre} requiere {campo} para confirmar el pago.')
        if len(valor) > limite:
            raise ValueError(f'El campo {campo} de {metodo.nombre} supera {limite} caracteres.')
        datos[f'{campo}_convenio'] = valor
    return datos

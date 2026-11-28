from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Mapping, Protocol
from uuid import UUID


@dataclass(frozen=True)
class CodigoQR:
    referencia_proveedor: str
    contenido: str
    vence_en: datetime


@dataclass(frozen=True)
class Confirmacion:
    evento: str
    transaccion: str
    referencia: UUID
    referencia_proveedor: str
    comercio: str
    monto: Decimal
    moneda: str


class AdaptadorRecaudo(Protocol):
    codigo: str
    entorno: str

    def crear_qr(self, *, comercio: str, referencia: UUID, monto: Decimal,
                 moneda: str, vence_en: datetime) -> CodigoQR:
        """La referencia debe servir como clave de idempotencia al reintentar."""
        ...

    def verificar_confirmacion(self, *, comercio: str, cuerpo: bytes,
                               cabeceras: Mapping[str, str]) -> Confirmacion:
        """Autentica el evento y devuelve solo confirmaciones definitivas."""
        ...

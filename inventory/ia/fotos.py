from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

FORMATOS = {'JPEG': 'image/jpeg', 'PNG': 'image/png', 'WEBP': 'image/webp'}
MAX_FOTOS = 5
MAX_BYTES = 8 * 1024 * 1024
MAX_BLOQUE = 2 * 1024 * 1024
MAX_PIXELES = 24_000_000
MEDIDAS = {'cuadrada': (1080, 1080), 'vertical': (1080, 1350)}


def abrir_foto(datos):
    try:
        with Image.open(BytesIO(datos)) as imagen:
            mime = FORMATOS.get(imagen.format)
            if not mime or imagen.width * imagen.height > MAX_PIXELES or getattr(imagen, 'n_frames', 1) != 1:
                raise ValueError
            imagen.verify()
        with Image.open(BytesIO(datos)) as imagen:
            return ImageOps.exif_transpose(imagen), mime
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
        raise ValueError('Selecciona una foto JPG, PNG o WebP válida y sin animación.') from None


def a_jpeg(imagen):
    # Componer transparencia sobre blanco antes de exportar sin metadatos.
    rgba = imagen.convert('RGBA')
    fondo = Image.new('RGB', rgba.size, 'white')
    fondo.paste(rgba, mask=rgba.getchannel('A'))
    salida = BytesIO()
    fondo.save(salida, format='JPEG', quality=90, optimize=True)
    return salida.getvalue()


def foto_para_proveedor(datos):
    imagen, _ = abrir_foto(datos)
    imagen.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
    return a_jpeg(imagen)


def normalizar_generada(datos, formato):
    imagen, _ = abrir_foto(datos)
    destino = MEDIDAS[formato]
    return a_jpeg(ImageOps.fit(imagen, destino, Image.Resampling.LANCZOS))

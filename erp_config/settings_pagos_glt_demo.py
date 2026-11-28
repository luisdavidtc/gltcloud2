"""Configuración optativa para una copia local del ERP."""
from .settings import *

ROOT_URLCONF = 'pagos_glt.demo'
TEMPLATES = [
    {
        **config,
        'OPTIONS': {
            **config['OPTIONS'],
            'context_processors': [
                *config['OPTIONS']['context_processors'],
                'pagos_glt.demo.contexto_demo',
            ],
        },
    }
    for config in TEMPLATES
]

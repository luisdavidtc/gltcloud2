"""Pruebas de los mensajes (pop-ups) del Superadministrador hacia los clientes."""

import io
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from platform_admin.context_processors import mensajes_plataforma
from platform_admin.forms import MensajePlataformaForm
from platform_admin.models import MensajeDescartado, MensajePlataforma
from tenants.models import Empresa

CustomUser = get_user_model()
E = MensajePlataforma.Estado


def png_bytes(tam=(40, 30), fmt='PNG'):
    buf = io.BytesIO()
    Image.new('RGB', tam, (200, 30, 30)).save(buf, fmt)
    return buf.getvalue()


class MensajesPlataformaTests(TestCase):

    def setUp(self):
        self.e1 = Empresa.objects.create(nombre_comercial='Uno', nit='901000001-1')
        self.e2 = Empresa.objects.create(nombre_comercial='Dos', nit='901000002-1')
        self.admin1 = CustomUser.objects.create_user(username='a1', password='x', role='admin', empresa=self.e1, email='a1@x.com')
        self.vend1 = CustomUser.objects.create_user(username='v1', password='x', role='vendedor', empresa=self.e1, email='v1@x.com')
        self.admin2 = CustomUser.objects.create_user(username='a2', password='x', role='admin', empresa=self.e2, email='a2@x.com')
        self.super = CustomUser.objects.create_superuser(username='root', password='x', email='r@x.com')

    def mensaje(self, estado=E.PUBLICADO, dias=3, empresas=(), todas=False, roles='', titulo='Aviso', **kw):
        ahora = timezone.now()
        m = MensajePlataforma.objects.create(
            titulo=titulo, contenido='Texto', estado=estado, dias_vigencia=dias, todas_las_empresas=todas, roles=roles,
            fecha_publicacion=ahora, fecha_fin=ahora + timedelta(days=dias), **kw)
        m.empresas.set(empresas)
        return m

    def pend(self, usuario):
        return MensajePlataforma.pendientes_para(usuario, usuario.empresa, usuario.role)

    # --- segmentación ---
    def test_segmenta_por_empresa(self):
        m = self.mensaje(empresas=[self.e1])
        self.assertEqual(self.pend(self.admin1), [m])
        self.assertEqual(self.pend(self.admin2), [])

    def test_todas_las_empresas(self):
        m = self.mensaje(todas=True)
        self.assertEqual(self.pend(self.admin1), [m])
        self.assertEqual(self.pend(self.admin2), [m])

    def test_segmenta_por_rol(self):
        m = self.mensaje(todas=True, roles='admin')
        self.assertEqual(self.pend(self.admin1), [m])
        self.assertEqual(self.pend(self.vend1), [])

    def test_solo_publicados_y_vigentes(self):
        for estado in (E.BORRADOR, E.PAUSADO, E.ARCHIVADO):
            self.mensaje(estado=estado, todas=True)
        vencido = self.mensaje(todas=True)
        MensajePlataforma.objects.filter(pk=vencido.pk).update(fecha_fin=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.pend(self.admin1), [])

    # --- cerrar con la X ---
    def test_cerrar_oculta_solo_para_ese_usuario(self):
        m = self.mensaje(todas=True)
        self.client.force_login(self.admin1)
        r = self.client.post(reverse('avisos:cerrar', args=[m.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(MensajeDescartado.objects.filter(mensaje=m, usuario=self.admin1).exists())
        self.assertEqual(self.pend(self.admin1), [])
        self.assertEqual(self.pend(self.vend1), [m])
        # cerrar dos veces no falla
        self.assertEqual(self.client.post(reverse('avisos:cerrar', args=[m.pk])).status_code, 200)

    def test_cerrar_solo_post_y_con_sesion(self):
        m = self.mensaje(todas=True)
        self.client.force_login(self.admin1)
        self.assertEqual(self.client.get(reverse('avisos:cerrar', args=[m.pk])).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.post(reverse('avisos:cerrar', args=[m.pk])).status_code, 302)
        self.assertFalse(MensajeDescartado.objects.exists())

    # --- aparición en el ERP ---
    def test_el_popup_aparece_en_el_erp_y_escapa_html(self):
        self.mensaje(todas=True, titulo='Mantenimiento')
        MensajePlataforma.objects.update(contenido='<script>alert(1)</script> https://glt.example/x')
        self.client.force_login(self.admin1)
        r = self.client.get(reverse('dashboard:index'))
        self.assertContains(r, 'aviso-plataforma')
        self.assertContains(r, 'Mantenimiento')
        self.assertNotContains(r, '<script>alert(1)</script>')
        self.assertContains(r, '&lt;script&gt;alert(1)&lt;/script&gt;')

    def test_no_aparece_si_no_esta_dirigido(self):
        self.mensaje(empresas=[self.e2])
        self.client.force_login(self.admin1)
        self.assertNotContains(self.client.get(reverse('dashboard:index')), 'aviso-plataforma')

    def test_no_se_muestra_en_modo_soporte_ni_al_superadmin(self):
        self.mensaje(todas=True)
        rf = RequestFactory()
        req = rf.get('/')
        req.user, req.empresa, req.rol_en_empresa, req.modo_soporte = self.super, self.e1, 'admin', True
        req.session = {}
        self.assertEqual(mensajes_plataforma(req), {})
        req.user, req.modo_soporte = self.admin1, True
        self.assertEqual(mensajes_plataforma(req), {})

    # --- panel del superadmin ---
    def test_solo_el_superadmin_gestiona(self):
        for usuario in (self.admin1, self.vend1):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(reverse('platform_admin:mensaje_list')).status_code, 403)
            self.assertEqual(self.client.post(reverse('platform_admin:mensaje_create'), {}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('platform_admin:mensaje_list')).status_code, 302)

    def test_crear_publicar_pausar_archivar_y_vista_previa(self):
        self.client.force_login(self.super)
        r = self.client.post(reverse('platform_admin:mensaje_create'), {
            'titulo': 'Mantenimiento', 'contenido': 'El sábado', 'dias_vigencia': 5,
            'empresas': [self.e1.pk], 'roles_sel': ['admin'], 'previsualizar': '1',
            'imagen': SimpleUploadedFile('x.png', png_bytes(), content_type='image/png'),
        })
        m = MensajePlataforma.objects.get()
        self.assertRedirects(r, reverse('platform_admin:mensaje_preview', args=[m.pk]))
        self.assertEqual(m.estado, E.BORRADOR)
        self.assertEqual(m.roles_lista, ['admin'])
        self.assertTrue(m.imagen_data_uri.startswith('data:image/webp;base64,'))
        self.assertContains(self.client.get(reverse('platform_admin:mensaje_preview', args=[m.pk])), 'aviso-plataforma')
        self.assertEqual(self.pend(self.admin1), [])  # borrador no se muestra
        self.client.post(reverse('platform_admin:mensaje_publicar', args=[m.pk]))
        m.refresh_from_db()
        self.assertEqual(m.estado, E.PUBLICADO)
        self.assertAlmostEqual((m.fecha_fin - m.fecha_publicacion).days, 5, delta=1)
        self.assertEqual(self.pend(self.admin1), [m])
        self.client.post(reverse('platform_admin:mensaje_pausar', args=[m.pk]))
        self.assertEqual(self.pend(self.admin1), [])
        fin = MensajePlataforma.objects.get(pk=m.pk).fecha_fin
        self.client.post(reverse('platform_admin:mensaje_publicar', args=[m.pk]))  # reanuda sin ampliar
        self.assertEqual(MensajePlataforma.objects.get(pk=m.pk).fecha_fin, fin)
        self.client.post(reverse('platform_admin:mensaje_archivar', args=[m.pk]))
        self.assertEqual(MensajePlataforma.objects.get(pk=m.pk).estado, E.ARCHIVADO)

    def test_acciones_del_panel_solo_por_post(self):
        m = self.mensaje(todas=True)
        self.client.force_login(self.super)
        for nombre in ('mensaje_publicar', 'mensaje_pausar', 'mensaje_archivar'):
            self.assertEqual(self.client.get(reverse(f'platform_admin:{nombre}', args=[m.pk])).status_code, 405)

    # --- validaciones del formulario ---
    def form(self, datos=None, archivos=None):
        base = {'titulo': 'T', 'contenido': 'C', 'dias_vigencia': 3, 'todas_las_empresas': 'on'}
        base.update(datos or {})
        return MensajePlataformaForm(base, archivos or {})

    def test_requiere_destino(self):
        f = self.form({'todas_las_empresas': ''})
        self.assertFalse(f.is_valid())
        self.assertIn('empresas', f.errors)

    def test_imagen_invalida_o_enorme(self):
        f = self.form(archivos={'imagen': SimpleUploadedFile('x.png', b'no soy imagen', content_type='image/png')})
        self.assertFalse(f.is_valid())
        self.assertIn('imagen', f.errors)
        grande = SimpleUploadedFile('g.png', png_bytes() + b'0' * (5 * 1024 * 1024))
        self.assertIn('imagen', self.form(archivos={'imagen': grande}).errors)

    def test_imagen_se_reduce(self):
        f = self.form(archivos={'imagen': SimpleUploadedFile('g.png', png_bytes((3000, 2000)))})
        self.assertTrue(f.is_valid(), f.errors)
        m = f.save()
        img = Image.open(io.BytesIO(bytes(m.imagen_datos)))
        self.assertLessEqual(max(img.size), 1000)

    def test_video_y_boton(self):
        self.assertTrue(self.form({'video_url': 'https://youtu.be/abc123'}).is_valid())
        self.assertTrue(self.form({'video_url': 'https://vimeo.com/123456'}).is_valid())
        self.assertTrue(self.form({'video_url': 'https://cdn.example.com/a.mp4'}).is_valid())
        self.assertIn('video_url', self.form({'video_url': 'https://example.com/pagina'}).errors)
        self.assertIn('boton_url', self.form({'boton_url': 'javascript:alert(1)'}).errors)
        self.assertIn('boton_url', self.form({'boton_texto': 'Ir'}).errors)
        f = self.form({'boton_url': 'https://glt.example/novedades'})
        self.assertTrue(f.is_valid(), f.errors)
        self.assertEqual(f.cleaned_data['boton_texto'], 'Ver más')

    def test_video_embebido(self):
        self.assertEqual(MensajePlataforma(video_url='https://www.youtube.com/watch?v=XYZ').video,
                         ('iframe', 'https://www.youtube.com/embed/XYZ'))
        self.assertEqual(MensajePlataforma(video_url='https://vimeo.com/987').video,
                         ('iframe', 'https://player.vimeo.com/video/987'))

    def test_dias_fuera_de_rango(self):
        self.assertIn('dias_vigencia', self.form({'dias_vigencia': 0}).errors)
        self.assertIn('dias_vigencia', self.form({'dias_vigencia': 400}).errors)

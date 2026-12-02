import tempfile
import threading
import unittest
from pathlib import Path

import cv2
import numpy as np

from bisagra.detectores import calibrar_referencia, locate, preparar_referencia
from bisagra.geometria import fit
from bisagra.perfiles import PREDETERMINADOS
from bisagra.proceso import calibrar, cargar_calibracion
from bisagra_escritorio.motor import candidatas, detectar, analizar_fotograma


class PerforacionesSinOverscanTests(unittest.TestCase):
    def imagen(self, lado, oscura=False):
        g=np.full((600,800),.08,np.float32)
        cajas={'left':(-45,220,90,360),'right':(710,220,850,360),
               'top':(320,-45,460,90),'bottom':(320,510,460,650)}
        x,y,ex,ey=cajas[lado]
        cv2.rectangle(g,(x,y),(ex,ey),.94,-1)
        return 1-g if oscura else g

    def test_cuatro_bordes_polaridades_y_plantillas_preparadas(self):
        for lado in ['left','right','top','bottom']:
            for oscura in [False,True]:
                with self.subTest(lado=lado,oscura=oscura):
                    g=self.imagen(lado,oscura)
                    a,t=calibrar_referencia(g,{'id':'parcial','roi':[0,0,1,1],
                                             'polarity':'dark' if oscura else 'bright','search_halo':True})
                    self.assertTrue(a['partial_calibration'])
                    self.assertEqual(a['clipped_side'],lado)
                    actual=cv2.warpAffine(g,np.float32([[1,0,3.25],[0,1,-2.5]]),(800,600),borderValue=.92 if oscura else .08)
                    for referencia in [a,preparar_referencia(t,a)]:
                        o=locate(actual,t,referencia,PREDETERMINADOS)
                        self.assertTrue(o['valid'],o)
                        self.assertFalse(o['rotation_eligible'])
                        np.testing.assert_allclose(o['displacement'],[3.25,-2.5],atol=.2)
                        r=fit([o],g.shape,{**PREDETERMINADOS,'model':'rigid-auto'})
                        self.assertEqual(r['model'],'translation')
                        np.testing.assert_allclose(np.array(r['matrix'])[:2,2],[-3.25,2.5],atol=.2)
                    self.assertEqual(len(preparar_referencia(t,a)['_prepared_parts']),2)
                    self.assertFalse(locate(np.full_like(g,.5),t,a,PREDETERMINADOS)['valid'])

    def test_no_inventa_esquinas_en_bordes_o_recortes_de_zona(self):
        g=np.full((600,800),.08,np.float32);g[:,710:]=.94
        with self.assertRaises(ValueError):calibrar_referencia(g,{'id':'borde','roi':[0,0,1,1]})
        self.assertEqual(candidatas(g,'super8'),[])
        g=np.full_like(g,.08);g[220:360,600:750]=.94
        with self.assertRaises(ValueError):calibrar_referencia(g,{'id':'zona_recortada','roi':[.8,.2,1,.8]})

    def test_repeticiones_siguen_siendo_ambiguas(self):
        g=self.imagen('right');g[30:171,710:]=.94
        with self.assertRaises(ValueError):calibrar_referencia(g,{'id':'dos','roi':[0,0,1,1]})
        a,t=calibrar_referencia(self.imagen('right'),{'id':'una','roi':[0,0,1,1],'search_halo':True})
        self.assertFalse(locate(g,t,a,PREDETERMINADOS)['valid'])

    def test_una_zona_amplia_no_duplica_otra_perforacion(self):
        g=np.full((600,800),.08,np.float32)
        g[80:221,710:]=.94
        # At low thresholds this film region is another candidate whose large
        # search ROI also contains the real hole above it.
        g[240:560,710:]=.55
        propuestas=candidatas(g,'super8')
        self.assertEqual(len(propuestas),1)
        self.assertLess(propuestas[0][1]['center'][1],240)

    def test_dos_perforaciones_con_margen_cerca_de_otro_borde(self):
        g=np.full((600,800),.08,np.float32)
        g[140:281,710:]=.94
        # Both left corners are visible. Only the surrounding bottom margin
        # extends beyond the sensor; the corner itself must remain usable.
        g[447:589,710:]=.94
        for giros in range(4):
            for oscura in [False,True]:
                with self.subTest(giros=giros,oscura=oscura):
                    imagen=np.ascontiguousarray(np.rot90(1-g if oscura else g,giros))
                    propuestas=candidatas(imagen,'super8')
                    self.assertEqual(len(propuestas),2)
                    centros=[a['center'] for _,a,_ in propuestas]
                    self.assertGreater(np.linalg.norm(np.array(centros[0])-centros[1]),250)
                    H,W=imagen.shape
                    dx,dy=[(1.25,-2.5),(-2.5,-1.25),(-1.25,2.5),(2.5,1.25)][giros]
                    actual=cv2.warpAffine(imagen,np.float32([[1,0,dx],[0,1,dy]]),(W,H),borderValue=.92 if oscura else .08)
                    observaciones=[]
                    for _,a,t in propuestas:
                        o=locate(actual,t,preparar_referencia(t,a),PREDETERMINADOS)
                        self.assertTrue(o['valid'],o)
                        np.testing.assert_allclose(o['displacement'],[dx,dy],atol=.2)
                        observaciones.append(o)
                    ajuste=fit(observaciones,imagen.shape,PREDETERMINADOS)
                    self.assertEqual(ajuste['status'],'accepted')
                    self.assertEqual(len(ajuste['inlier_anchors']),2)
                    np.testing.assert_allclose(np.array(ajuste['matrix'])[:2,2],[-dx,-dy],atol=.2)

    def test_deteccion_calibracion_guardada_y_estabilizacion(self):
        with tempfile.TemporaryDirectory() as temporal:
            raiz=Path(temporal)/'originales';raiz.mkdir()
            g=self.imagen('right')
            for i in range(8):
                actual=cv2.warpAffine(g,np.float32([[1,0,i],[0,1,-2*i]]),(800,600),borderValue=.08)
                cv2.imwrite(str(raiz/f'{i:05}.png'),np.uint16(actual*65535))
            propuesta=detectar(raiz,0,8,'super8',2,lambda *a:None,threading.Event(),reference_index=0)
            self.assertTrue(propuesta['proposals'])
            perfil={'film_format':'super8','anchors':[p['anchor'] for p in propuesta['proposals']],
                    'physical':{'perforation_mm':[1.,1.],'source':'Geometría sintética'},
                    'capture':{'pixels_per_mm':141.}}
            calibrar(raiz/'00000.png',perfil,Path(temporal)/'calibracion')
            cal,perfil,referencia,plantillas=cargar_calibracion(Path(temporal)/'calibracion')
            self.assertTrue(cal['anchors'][0]['partial_calibration'])
            for i,entrada in enumerate(propuesta['files']):
                fila,_=analizar_fotograma((raiz,entrada,i,cal,perfil,referencia,plantillas,threading.Event(),False))
                self.assertEqual(fila['status'],'accepted',fila)
                np.testing.assert_allclose(np.array(fila['matrix'])[:2,2],[-i,2*i],atol=.2)


if __name__=='__main__':unittest.main()

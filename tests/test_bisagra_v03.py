import unittest,json,tempfile
from pathlib import Path
import numpy as np,cv2
from bisagra.detectores import calibrar_referencia,locate
from bisagra.geometria import fit
from bisagra.perfiles import PREDETERMINADOS,validate
from bisagra.segmentacion import segmentar_registros

class PhysicalRecoveryTests(unittest.TestCase):
    def test_clipped_perforation_recovers_without_inventing_center(self):
        g=np.full((600,800),.05,np.float32);cv2.rectangle(g,(24,200),(124,340),.95,-1)
        referencia,plantilla=calibrar_referencia(g,{'id':'hole','roi':[0,.1,.3,.9]})
        actual=cv2.warpAffine(g,np.float32([[1,0,-45.4],[0,1,8.2]]),(800,600),borderValue=.05)
        resultado=locate(actual,plantilla,referencia,PREDETERMINADOS)
        self.assertTrue(resultado['valid'],resultado);self.assertEqual(resultado['mode'],'partial')
        np.testing.assert_allclose(resultado['displacement'],[-45.4,8.2],atol=.5)
        self.assertFalse(resultado['rotation_eligible'])

    def test_occluded_bottom_and_single_corner(self):
        g=np.full((600,800),.05,np.float32);cv2.rectangle(g,(50,200),(150,340),.95,-1)
        referencia,plantilla=calibrar_referencia(g,{'id':'hole','roi':[0,.1,.3,.9]})
        actual=g.copy();actual[280:370,:220]=.05
        r=locate(actual,plantilla,referencia,PREDETERMINADOS)
        # A straight occlusion creates two new bottom corners: two equally
        # plausible translations must remain rejected, not arbitrarily selected.
        self.assertFalse(r['valid'],r)
        self.assertEqual(r['partial_attempt']['reason'],'partial_corners_disagree')
        actual[:,:110]=.05
        r=locate(actual,plantilla,referencia,PREDETERMINADOS)
        self.assertFalse(r['valid'],r)

    def test_edges_have_only_their_normal_axis(self):
        g=np.full((800,1000),.05,np.float32);g[100:700,100:900]=.9
        actual=cv2.warpAffine(g,np.float32([[1,0,7.4],[0,1,-4.6]]),(1000,800),borderValue=.05)
        referencias=[{'id':'left','kind':'film_edge','physical_verified':True,'normal_axis':'x','roi':[.03,.2,.2,.8]},
                 {'id':'top','kind':'film_edge','physical_verified':True,'normal_axis':'y','roi':[.3,.03,.7,.2]}]
        observaciones=[]
        for a in referencias:
            informacion,plantilla=calibrar_referencia(g,a);o=locate(actual,plantilla,informacion,PREDETERMINADOS);self.assertTrue(o['valid'],o);observaciones.append(o)
        self.assertEqual(fit(observaciones[:1],g.shape,PREDETERMINADOS)['reason'],'physical_reference_underconstrained')
        resultado=fit(observaciones,g.shape,PREDETERMINADOS);self.assertEqual(resultado['status'],'accepted')
        np.testing.assert_allclose(np.array(resultado['matrix'])[:2,2],[-7.4,4.6],atol=.3)
        point={'valid':True,'current_center':[100,100],'reference_center':[110,100],'quality':1}
        self.assertEqual(fit([point,*observaciones],g.shape,PREDETERMINADOS)['reason'],'physical_edge_disagrees')

    def test_physical_patch_and_verification_required(self):
        rng=np.random.default_rng(9);g=np.full((600,800),.05,np.float32)
        g[180:270,200:290]=cv2.GaussianBlur(rng.uniform(.1,.9,(90,90)).astype(np.float32),(5,5),.7)
        a={'id':'mark','kind':'physical_patch','physical_verified':True,'roi':[.1,.1,.6,.8],'template_roi':[.25,.3,.3625,.45]}
        informacion,plantilla=calibrar_referencia(g,a)
        actual=cv2.warpAffine(g,np.float32([[1,0,9],[0,1,5]]),(800,600))
        resultado=locate(actual,plantilla,informacion,PREDETERMINADOS);self.assertTrue(resultado['valid'],resultado)
        np.testing.assert_allclose(resultado['displacement'],[9,5],atol=.2)
        with self.assertRaises(ValueError):validate({'film_format':'custom','anchors':[{**a,'physical_verified':False}]})

class SegmentationTests(unittest.TestCase):
    def test_edge_pipeline_segmentation_across_batches_and_resume(self):
        from bisagra.proceso import calibrar,analizar
        from bisagra.informe import informe
        with tempfile.TemporaryDirectory() as directory:
            d=Path(directory);fuente=d/'source';fuente.mkdir()
            g=np.full((400,500),2000,np.uint16);g[50:350,50:450]=55000
            for i in range(37):
                fotograma=np.full_like(g,2000) if 31<=i<=33 else g
                cv2.imwrite(str(fuente/f'{i:05d}.png'),fotograma)
            perfil={'film_format':'custom','settings':{'max_width':500},'anchors':[
                {'id':'left','kind':'film_edge','physical_verified':True,'normal_axis':'x','roi':[.02,.2,.2,.8]},
                {'id':'top','kind':'film_edge','physical_verified':True,'normal_axis':'y','roi':[.3,.02,.7,.2]}]}
            calibrar(fuente/'00000.png',perfil,d/'cal')
            resultado=analizar(fuente,d/'cal',d/'run')
            self.assertEqual(resultado['accepted'],34)
            segmentos=json.loads((d/'run'/'segments.json').read_text())
            self.assertEqual([s['start_ordinal'] for s in segmentos['segments']],[0,31,34])
            self.assertEqual(analizar(fuente,d/'cal',d/'run',resume=True),resultado)
            self.assertEqual(json.loads((d/'run'/'segments.json').read_text()),segmentos)
            resumen=informe(d/'run',d/'report')
            self.assertEqual(resumen['segmentation']['events'],segmentos['events'])

    def filas(self,states,positions=None):
        positions=positions or [0]*len(states)
        return [{'ordinal':i,'source':{'name':f'{i:05d}.png'},'status':s,'reason':'physical_consensus' if s=='accepted' else 'no_physical_reference',
                 'metadata':{'analysis_shape':[800,1000]},'matrix':[[1,0,positions[i]],[0,1,0],[0,0,1]] if s=='accepted' else None} for i,s in enumerate(states)]

    def test_loss_reacquisition_and_transient_failure(self):
        rows=self.filas(['accepted','review','accepted','review','review','review','accepted'])
        resultado=segmentar_registros(rows,PREDETERMINADOS)
        self.assertEqual([s['start_index'] for s in resultado['segments']],[0,3,6])
        self.assertEqual(resultado['segments'][1]['state'],'review')
        self.assertFalse(resultado['automatic_recalibration'])
        self.assertEqual(resultado,segmentar_registros(rows[:3]+rows[3:],PREDETERMINADOS))

    def test_persistent_jump_not_single_transport_jump(self):
        rows=self.filas(['accepted']*9,[0,100,0,0,100,101,102,103,104])
        resultado=segmentar_registros(rows,PREDETERMINADOS)
        self.assertEqual([s['start_index'] for s in resultado['segments']],[0,4])
        self.assertEqual(resultado['segments'][1]['trigger'],'persistent_registration_change')

    def test_geometry_change_immediate(self):
        rows=self.filas(['accepted','review']);rows[1]['reason']='geometry_changed_requires_new_capture_calibration'
        resultado=segmentar_registros(rows,PREDETERMINADOS,step=5)
        self.assertEqual(resultado['segments'][1]['trigger'],'geometry_changed')
        self.assertEqual(resultado['boundary_resolution_frames'],5)

if __name__=='__main__':unittest.main()

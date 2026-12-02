"""Masked contour refinement for newly calibrated sensor-corner perforations.

The compact corner establishes an unambiguous position. Longer visible edges
can refine that position, but do not create additional physical-anchor votes.
Legacy templates and other clipping geometries never enter this path.
"""
import cv2
import numpy as np


def ventana(imagen,x,y,w,h):
    salida=np.zeros((h,w),np.float32);valida=np.zeros((h,w),np.uint8);H,W=imagen.shape
    x0=max(0,x);y0=max(0,y);x1=min(W,x+w);y1=min(H,y+h)
    if x1>x0 and y1>y0:
        salida[y0-y:y1-y,x0-x:x1-x]=imagen[y0:y1,x0:x1]
        valida[y0-y:y1-y,x0-x:x1-x]=255
    return salida,valida


def mascara_contorno(imagen,ancla,origen,shape,delta=(0,0),banda=9):
    """Physical perimeter only; crop/sensor boundaries and hole texture excluded."""
    H,W=shape;h,w=imagen.shape;ox,oy=origen;dx,dy=delta
    x,y,vw,vh=ancla['visible_hole_box'];lados=ancla['clipped_sides']
    ys,xs=np.ogrid[:h,:w];xs=xs+ox;ys=ys+oy
    region=(xs>=8)&(xs<W-8)&(ys>=8)&(ys<H-8)
    ancho=max(10,.2*min(vw,vh));perimetro=np.zeros((h,w),bool)
    if 'left' not in lados:perimetro|=np.abs(xs-(x+dx))<=ancho
    if 'right' not in lados:perimetro|=np.abs(xs-(x+vw+dx))<=ancho
    if 'top' not in lados:perimetro|=np.abs(ys-(y+dy))<=ancho
    if 'bottom' not in lados:perimetro|=np.abs(ys-(y+vh+dy))<=ancho
    bordes=cv2.Canny(np.uint8(np.clip(imagen,0,1)*255),25,70)
    mascara=cv2.dilate(bordes,np.ones((banda,banda),np.uint8))
    mascara[~(region&perimetro)]=0
    return mascara


def informa_ambos_ejes(imagen,mascara):
    if np.count_nonzero(mascara)<64:return False
    gx=cv2.Sobel(imagen,cv2.CV_32F,1,0)[mascara>0];gy=cv2.Sobel(imagen,cv2.CV_32F,0,1)[mascara>0]
    v=np.linalg.eigvalsh([[np.sum(gx*gx),np.sum(gx*gy)],[np.sum(gx*gy),np.sum(gy*gy)]])
    return bool(v[1]>1e-8 and v[0]>.01*v[1])


def localizar_con_contorno(current,template,anchor,settings):
    from .detectores import localizar_parte_fisica
    x,y,w,h=anchor['box'];sx,sy,sw,sh=anchor['seed_box']
    semilla=template[sy-y:sy-y+sh,sx-x:sx-x+sw].copy()
    orden={k:v for k,v in anchor.items() if not k.startswith('_')}
    orden.update(box=anchor['seed_box'],center=[sx+sw/2,sy+sh/2])
    seed=localizar_parte_fisica(current,semilla,orden,settings)
    diagnostico={'applied':False,'reason':'compact_seed_not_valid','trials':[]}
    resultado={**seed,'mode':'calibrated_partial','rotation_eligible':False,'contour_refinement':diagnostico}
    if not seed['valid']:return resultado
    delta=np.array(seed['displacement']);centro=np.array(anchor['center'])
    resultado.update(reference_center=anchor['center'],current_center=(centro+delta).tolist())
    diagnostico.update(reason='contour_not_reliable',seed_displacement=delta.tolist())
    if anchor.get('polarity','bright')=='dark':current=1-current
    salto=np.rint(delta).astype(int);origen=(int(x+salto[0]),int(y+salto[1]))
    actual,valida=ventana(current,*origen,w,h);pruebas=[]
    for banda in (5,9,13):
        mr=mascara_contorno(template,anchor,(x,y),current.shape,banda=banda)
        ma=mascara_contorno(actual,anchor,origen,current.shape,delta,banda)
        ma=cv2.bitwise_and(ma,valida);nr=np.count_nonzero(mr);na=np.count_nonzero(ma)
        prueba={'band':banda,'valid':False,'reference_pixels':int(nr),'current_pixels':int(na)}
        if nr<64 or na<max(64,.65*nr) or not informa_ambos_ejes(template,mr) or not informa_ambos_ejes(actual,ma):
            pruebas.append({**prueba,'reason':'insufficient_physical_contour'});continue
        inicial=np.float32([[1,0,delta[0]-salto[0]],[0,1,delta[1]-salto[1]]])
        try:
            cc,m=cv2.findTransformECCWithMask(template,actual,mr,ma,inicial,cv2.MOTION_TRANSLATION,
                (cv2.TERM_CRITERIA_COUNT|cv2.TERM_CRITERIA_EPS,80,1e-6),3)
            rc,vuelta=cv2.findTransformECCWithMask(actual,template,ma,mr,cv2.invertAffineTransform(m),cv2.MOTION_TRANSLATION,
                (cv2.TERM_CRITERIA_COUNT|cv2.TERM_CRITERIA_EPS,80,1e-6),3)
        except cv2.error:
            pruebas.append({**prueba,'reason':'ecc_failed'});continue
        if not np.isfinite([cc,rc]).all() or not np.isfinite(m).all() or not np.isfinite(vuelta).all():
            pruebas.append({**prueba,'reason':'nonfinite_refinement'});continue
        desplazamiento=salto+m[:,2];cierre=float(np.linalg.norm(m[:,2]+vuelta[:,2]));cambio=float(np.linalg.norm(desplazamiento-delta))
        valido=min(cc,rc)>=max(settings['ecc_min'],.88) and cierre<=min(settings['roundtrip_max_px'],.8) and cambio<=settings['partial_consensus_px']
        pruebas.append({**prueba,'valid':bool(valido),'reason':'ok' if valido else 'contour_seed_or_roundtrip_disagrees',
            'score':float(min(cc,rc)),'roundtrip_px':cierre,'seed_difference_px':cambio,'displacement':desplazamiento.tolist()})
    diagnostico['trials']=pruebas;buenas=[p for p in pruebas if p['valid']]
    if len(buenas)<2:return resultado
    candidatos=np.array([p['displacement'] for p in buenas]);nuevo=np.median(candidatos,axis=0)
    if np.max(np.linalg.norm(candidatos-nuevo,axis=1))>.3:
        diagnostico['reason']='mask_widths_disagree';return resultado
    roi=seed.get('allowed_center_roi')
    punto=np.asarray(orden['center'])+nuevo
    if roi is not None and not(roi[0]<=punto[0]<roi[2] and roi[1]<=punto[1]<roi[3]):
        diagnostico['reason']='refined_seed_outside_roi';return resultado
    if np.linalg.norm(nuevo)>settings['max_translation_fraction']*np.hypot(*current.shape):
        diagnostico['reason']='capture_motion_limits';return resultado
    diagnostico.update(applied=True,reason='physical_contour_agrees',displacement=nuevo.tolist())
    resultado.update(displacement=nuevo.tolist(),current_center=(centro+nuevo).tolist(),
        quality=float(min(seed['quality'],min(p['score'] for p in buenas))),refinement_source='masked_physical_contour',
        ecc=float(min(p['score'] for p in buenas)),roundtrip_px=float(max(p['roundtrip_px'] for p in buenas)))
    return resultado

"""Physical templates, multi-threshold calibration, and explicit ambiguity rejection."""
import cv2,numpy as np

def region_pixeles(roi,shape):
    h,w=shape;return [round(v*s) for v,s in zip(roi,[w,h,w,h])]

def bordes(g):
    suavizado=cv2.GaussianBlur(g,(3,3),.7)
    dx=cv2.Sobel(suavizado,cv2.CV_32F,1,0,ksize=3);dy=cv2.Sobel(suavizado,cv2.CV_32F,0,1,ksize=3)
    return cv2.magnitude(dx,dy)

def preparar_referencia(template,anchor):
    """Immutable reference gradients/corners reused by native frame workers."""
    preparado={**anchor,'_template_edges':bordes(template)}
    if anchor.get('kind','perforation')=='perforation':
        if anchor.get('contour_refinement_schema')==1:
            x,y,_,_=anchor['box'];sx,sy,sw,sh=anchor['seed_box']
            template=template[sy-y:sy-y+sh,sx-x:sx-x+sw].copy()
            anchor={**anchor,'box':anchor['seed_box'],'center':[sx+sw/2,sy+sh/2]}
        h,w=template.shape;cw=max(12,round(w*.42));ch=max(12,round(h*.42));x,y,_,_=anchor['box'];partes=[]
        for nombre,ox,oy in [('tl',0,0),('tr',w-cw,0),('bl',0,h-ch),('br',w-cw,h-ch)]:
            plantilla=template[oy:oy+ch,ox:ox+cw].copy()
            suborden={**anchor,'perforation_center':anchor.get('perforation_center',anchor['center']),
                 'box':[x+ox,y+oy,cw,ch],'center':[x+ox+cw/2,y+oy+ch/2],'_template_edges':bordes(plantilla)}
            if nombre in anchor.get('visible_corners',['tl','tr','bl','br']):
                partes.append((nombre,plantilla,suborden))
        preparado['_prepared_parts']=partes
        # A second, nonoverlapping half-template can retain an intact corner
        # when a smaller patch is dominated by a scratch or changing surround.
        cw=max(12,w//2);ch=max(12,h//2);alternativas={}
        for nombre,ox,oy in [('tl',0,0),('tr',w-cw,0),('bl',0,h-ch),('br',w-cw,h-ch)]:
            if nombre not in anchor.get('visible_corners',['tl','tr','bl','br']):continue
            plantilla=template[oy:oy+ch,ox:ox+cw].copy()
            suborden={**anchor,'perforation_center':anchor.get('perforation_center',anchor['center']),
                      'box':[x+ox,y+oy,cw,ch],'center':[x+ox+cw/2,y+oy+ch/2],
                      '_template_edges':bordes(plantilla)}
            alternativas[nombre]=(plantilla,suborden)
        preparado['_geometry_alternatives']=alternativas
    return preparado

def calibrar_referencia(g,anchor):
    if anchor.get('kind','perforation')!='perforation':
        from .referencias_fisicas import calibrar_referencia_fisica
        return calibrar_referencia_fisica(g,anchor)
    if anchor.get('polarity','bright')=='dark':g=1-g
    x0,y0,x1,y1=region_pixeles(anchor['roi'],g.shape);roi=g[y0:y1,x0:x1]
    lo,hi=np.percentile(roi,[5,99.8]);grupos=[]
    if hi-lo<.05:raise ValueError(f'{anchor["id"]}: contraste insuficiente')
    # Clear film can sit above the lower thresholds along with the hole.
    # Include high thresholds while still requiring three distinct levels.
    for fraccion in (.35,.5,.65,.8,.85,.9,.95):
        binaria=np.uint8(roi>lo+fraccion*(hi-lo))*255
        contornos,_=cv2.findContours(binaria,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        for c in contornos:
            x,y,w,h=cv2.boundingRect(c);area=cv2.contourArea(c)
            if x<3 or y<3 or x+w>roi.shape[1]-3 or y+h>roi.shape[0]-3:continue
            if min(w,h)<12 or not .15<w/h<6 or area/(w*h)<.72:continue
            if area<.002*roi.size or area>.6*roi.size:continue
            centro=np.array([x+w/2+x0,y+h/2+y0]);limites=[x+x0,y+y0,w,h]
            grupo=next((p for p in grupos if np.linalg.norm(p[0]['center']-centro)<.15*min(w,h)),None)
            elemento={'center':centro,'bbox':limites,'level':fraccion}
            if grupo is None:grupos.append([elemento])
            else:grupo.append(elemento)
    grupos=[p for p in grupos if len(set(i['level'] for i in p))>=3]
    if not grupos:return calibrar_perforacion_recortada(g,anchor)
    if len(grupos)!=1:raise ValueError(f'{anchor["id"]}: {len(grupos)} perforaciones completas inequívocas; elige otra referencia o una zona más estrecha')
    grupo=grupos[0];limites=np.median([p['bbox'] for p in grupo],axis=0).astype(int)
    x,y,w,h=limites;margen=max(4,round(min(w,h)*.08));tx=max(x0,x-margen);ty=max(y0,y-margen);ex=min(x1,x+w+margen);ey=min(y1,y+h+margen)
    plantilla=g[ty:ey,tx:ex].copy()
    return {**anchor,'box':[int(v) for v in [tx,ty,ex-tx,ey-ty]],'center':np.median([p['center'] for p in grupo],axis=0).tolist(),'hole_size':[int(w),int(h)]},plantilla

def lado_recortado(x,y,w,h,shape):
    """Only a single sensor edge may hide the other two physical corners."""
    H,W=shape
    lados=[lado for lado,toca in [('left',x<4),('top',y<4),
           ('right',x+w>W-4),('bottom',y+h>H-4)] if toca]
    return lados[0] if len(lados)==1 else None


def lados_recortados(x,y,w,h,shape):
    """Sensor intersections; opposite sides cannot describe a clipped corner."""
    H,W=shape
    return [lado for lado,toca in [('left',x<4),('top',y<4),
           ('right',x+w>W-4),('bottom',y+h>H-4)] if toca]


def lados_ancla(anchor):
    return anchor.get('clipped_sides') or ([anchor['clipped_side']] if anchor.get('clipped_side') else [])

def calibrar_perforacion_recortada(g,anchor):
    """Calibrate visible geometry, excluding the fixed sensor border.

    g already has bright polarity. The stored center is a template landmark,
    never an inferred center of the unobserved complete perforation.
    """
    x0,y0,x1,y1=region_pixeles(anchor['roi'],g.shape);roi=g[y0:y1,x0:x1]
    lo,hi=np.percentile(roi,[5,99.8]);grupos=[]
    for nivel in (.35,.5,.65,.7,.75,.8,.85):
        contornos,_=cv2.findContours(np.uint8(roi>lo+nivel*(hi-lo))*255,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        for c in contornos:
            x,y,w,h=cv2.boundingRect(c);lado=lado_recortado(x+x0,y+y0,w,h,g.shape)
            if lado is None or min(w,h)<16 or not .2<w/h<5 or cv2.contourArea(c)<.75*w*h:continue
            # A crop of the user ROI is not evidence of a clipped sensor edge.
            if (lado!='left' and x<3) or (lado!='top' and y<3) or (lado!='right' and x+w>roi.shape[1]-3) or (lado!='bottom' and y+h>roi.shape[0]-3):continue
            if w*h>.6*roi.size:continue
            margen=max(6,round(min(w,h)*.08));X=x+x0;Y=y+y0
            tx=max(x0,X-margen);ty=max(y0,Y-margen);ex=min(x1,X+w+margen);ey=min(y1,Y+h+margen)
            # Remove the sensor boundary and retain both corners on the opposite side.
            if lado=='left':tx=max(X+margen,X+round(w*.4))
            elif lado=='right':ex=min(X+w-margen,X+round(w*.6))
            elif lado=='top':ty=max(Y+margen,Y+round(h*.4))
            else:ey=min(Y+h-margen,Y+round(h*.6))
            H,W=g.shape
            # Keep the physical corners when only their surrounding margin
            # reaches another sensor edge. Never include that fixed edge.
            if lado!='left':tx=max(tx,3)
            if lado!='top':ty=max(ty,3)
            if lado!='right':ex=min(ex,W-3)
            if lado!='bottom':ey=min(ey,H-3)
            if min(ex-tx,ey-ty)<24:continue
            # Both perpendicular edges must separate the bright hole from darker film.
            if lado in ('left','right'):
                interior=g[Y+margen:Y+h-margen,tx+margen:ex-margen]
                exteriores=[g[ty:Y,tx+margen:ex-margen],g[Y+h:ey,tx+margen:ex-margen]]
            else:
                interior=g[ty+margen:ey-margen,X+margen:X+w-margen]
                exteriores=[g[ty+margen:ey-margen,tx:X],g[ty+margen:ey-margen,X+w:ex]]
            if not interior.size or any(not p.size or np.median(interior)-np.median(p)<.04 for p in exteriores):continue
            centro=np.array([X+w/2,Y+h/2])
            grupo=next((p for p in grupos if p[0]['side']==lado and np.linalg.norm(p[0]['center']-centro)<.15*min(w,h)),None)
            elemento={'side':lado,'center':centro,'box':[tx,ty,ex,ey],'visible_box':[X,Y,w,h],'size':[w,h],'level':nivel}
            if grupo is None:grupos.append([elemento])
            else:grupo.append(elemento)
    grupos=[p for p in grupos if len({e['level'] for e in p})>=3]
    if not grupos:
        from .esquinas_recortadas import calibrar_esquina_sensor
        return calibrar_esquina_sensor(g,anchor)
    if len(grupos)!=1:raise ValueError(f'{anchor["id"]}: no hay una perforación inequívoca con dos esquinas visibles; amplía la zona o elige otra referencia')
    grupo=grupos[0];lado=grupo[0]['side'];tx,ty,ex,ey=np.median([p['box'] for p in grupo],axis=0).astype(int)
    esquinas={'left':['tr','br'],'right':['tl','bl'],'top':['bl','br'],'bottom':['tl','tr']}[lado]
    plantilla=g[ty:ey,tx:ex].copy();h,w=plantilla.shape
    cw=max(12,round(w*.42));ch=max(12,round(h*.42))
    for nombre,ox,oy in [('tl',0,0),('tr',w-cw,0),('bl',0,h-ch),('br',w-cw,h-ch)]:
        if nombre not in esquinas:continue
        parte=plantilla[oy:oy+ch,ox:ox+cw]
        dx=cv2.Sobel(parte,cv2.CV_32F,1,0);dy=cv2.Sobel(parte,cv2.CV_32F,0,1)
        valores=np.linalg.eigvalsh([[np.mean(dx*dx),np.mean(dx*dy)],[np.mean(dx*dy),np.mean(dy*dy)]])
        if parte.std()<.015 or valores[0]<.01*valores[1]:
            raise ValueError(f'{anchor["id"]}: hacen falta dos esquinas que observen ambos ejes')
    informacion={**anchor,'box':[int(tx),int(ty),int(ex-tx),int(ey-ty)],
                 'center':[float((tx+ex)/2),float((ty+ey)/2)],
                 'hole_size':np.median([p['size'] for p in grupo],axis=0).astype(int).tolist(),
                 'visible_hole_box':np.median([p['visible_box'] for p in grupo],axis=0).astype(int).tolist(),
                 'partial_calibration':True,'clipped_side':lado,'visible_corners':esquinas}
    return informacion,plantilla

def localizar_completa(current,template,anchor,settings):
    if anchor.get('polarity','bright')=='dark':current=1-current
    x0,y0,x1,y1=region_pixeles(anchor.get('search_roi',anchor['roi']),current.shape)
    centro_zona=[x0,y0,x1,y1];th,tw=template.shape
    halo=anchor.get('search_halo',False)
    if halo:
        # ROI bounds allowed physical centers, not the entire template footprint.
        # Include surrounding pixels to avoid clipping a complete hole at the ROI edge.
        h,w=current.shape;hx=(tw+1)//2+2;hy=(th+1)//2+2
        x0=max(0,x0-hx);x1=min(w,x1+hx);y0=max(0,y0-hy);y1=min(h,y1+hy)
    busqueda=current[y0:y1,x0:x1]
    if busqueda.shape[0]<th or busqueda.shape[1]<tw:return {'valid':False,'reason':'roi_too_small'}
    a=bordes(busqueda);b=anchor['_template_edges'] if '_template_edges' in anchor else bordes(template)
    puntuaciones=cv2.matchTemplate(a,b,cv2.TM_CCORR_NORMED)
    if halo:
        cx,cy=anchor.get('perforation_center',anchor['center']);rx,ry,_,_=anchor['box']
        xs=x0+np.arange(puntuaciones.shape[1])+cx-rx;ys=y0+np.arange(puntuaciones.shape[0])+cy-ry
        puntuaciones[:,(xs<centro_zona[0])|(xs>=centro_zona[2])]=-1
        puntuaciones[(ys<centro_zona[1])|(ys>=centro_zona[3]),:]=-1
        if '_motion_limit_px' in anchor:
            fuera=(xs[None,:]-cx)**2+(ys[:,None]-cy)**2>anchor['_motion_limit_px']**2
            puntuaciones[fuera]=-1
    # Normalized correlation is undefined in blank windows; numerical noise must
    # never turn them into perfect physical matches.
    energia=cv2.boxFilter(a*a,-1,(tw,th),normalize=False,anchor=(0,0))[:puntuaciones.shape[0],:puntuaciones.shape[1]]
    puntuaciones[energia<max(1e-8,float(np.sum(b*b))*.01)]=-1
    _,mejor,_,xy=cv2.minMaxLoc(puntuaciones);px,py=xy
    otra=puntuaciones.copy();radio=max(3,round(min(tw,th)*.3))
    otra[max(0,py-radio):py+radio+1,max(0,px-radio):px+radio+1]=-1
    segundo=float(otra.max());separacion=float(mejor-segundo)
    resultado={'template_score':float(mejor),'peak_gap':separacion,'valid':False}
    if halo:resultado.update(search_halo=True,search_window=[x0,y0,x1,y1],allowed_center_roi=centro_zona)
    if mejor<settings['template_score_min']:return {**resultado,'reason':'weak_physical_match'}
    if separacion<settings['peak_gap_min']:return {**resultado,'reason':'ambiguous_physical_match'}
    if px==0 or py==0 or px==puntuaciones.shape[1]-1 or py==puntuaciones.shape[0]-1:return {**resultado,'reason':'search_boundary'}
    candidata=busqueda[py:py+th,px:px+tw].copy()
    referencia_ecc=b if anchor.get('_refinement_edges') else template
    candidata_ecc=bordes(candidata) if anchor.get('_refinement_edges') else candidata
    try:
        cc,M=cv2.findTransformECC(referencia_ecc,candidata_ecc,np.eye(2,3,dtype=np.float32),cv2.MOTION_TRANSLATION,(cv2.TERM_CRITERIA_COUNT|cv2.TERM_CRITERIA_EPS,50,1e-5),None,3)
        inverso,R=cv2.findTransformECC(candidata_ecc,referencia_ecc,np.eye(2,3,dtype=np.float32),cv2.MOTION_TRANSLATION,(cv2.TERM_CRITERIA_COUNT|cv2.TERM_CRITERIA_EPS,50,1e-5),None,3)
    except cv2.error:return {**resultado,'reason':'ecc_failed'}
    if not np.isfinite(cc) or not np.isfinite(inverso) or not np.all(np.isfinite(M)) or not np.all(np.isfinite(R)):return {**resultado,'reason':'nonfinite_refinement'}
    ida_vuelta=float(np.linalg.norm(M[:,2]+R[:,2]));refx,refy,_,_=anchor['box']
    desplazamiento=np.array([x0+px-refx,y0+py-refy])+M[:,2]
    resultado.update(ecc=float(cc),roundtrip_px=ida_vuelta,current_center=(np.array(anchor['center'])+desplazamiento).tolist(),reference_center=anchor['center'],displacement=desplazamiento.tolist())
    if not np.all(np.isfinite(desplazamiento)) or np.linalg.norm(M[:,2])>4:return {**resultado,'reason':'ecc_unstable'}
    if halo:
        referencias_fisicas=np.asarray(anchor.get('perforation_center',anchor['center']))+desplazamiento
        if not(centro_zona[0]<=referencias_fisicas[0]<centro_zona[2] and centro_zona[1]<=referencias_fisicas[1]<centro_zona[3]):
            return {**resultado,'reason':'refined_center_outside_roi'}
    if min(cc,inverso)<settings['ecc_min'] or ida_vuelta>settings['roundtrip_max_px']:return {**resultado,'reason':'refinement_disagrees'}
    resultado.update(valid=True,reason='ok',quality=float(min(mejor,cc,inverso)))
    if anchor.get('_refinement_edges'):resultado['refinement_source']='physical_edges'
    return resultado

def localizar_parte_fisica(current,template,anchor,settings):
    resultado=localizar_completa(current,template,anchor,settings)
    if not resultado['valid'] and resultado['reason'] in ('ecc_failed','ecc_unstable','refinement_disagrees'):
        alternativa=localizar_completa(current,template,{**anchor,'_refinement_edges':True},settings)
        if alternativa['valid']:
            alternativa['intensity_failure']=resultado['reason']
            return alternativa
    if not resultado['valid'] and 'search_roi' not in anchor:
        # A transport jump can move a perfectly visible hole out of its initial
        # proposal ROI. Search within capture motion limits, keeping the unique
        # peak, refinement and physical-center checks for reacquisition.
        h,w=current.shape;radio=settings['max_translation_fraction']*np.hypot(h,w)
        cx,cy=anchor.get('perforation_center',anchor['center'])
        zona=[max(0,(cx-radio)/w),max(0,(cy-radio)/h),min(1,(cx+radio)/w),min(1,(cy+radio)/h)]
        ampliada={**anchor,'search_roi':zona,'search_halo':True,'_motion_limit_px':radio}
        recuperada=localizar_parte_fisica(current,template,ampliada,settings)
        if recuperada['valid']:
            recuperada['search_recovery']='capture_motion_limits'
            recuperada['initial_failure']=resultado['reason']
            return recuperada
    return resultado

def locate(current,template,anchor,settings):
    resultado=localizar_referencia(current,template,anchor,settings)
    if settings.get('model')=='physical-auto' and anchor.get('kind','perforation')=='perforation':
        preparado=anchor if '_prepared_parts' in anchor else preparar_referencia(template,anchor)
        estricto={**settings,'template_score_min':settings['partial_score_min'],
                  'peak_gap_min':max(settings['peak_gap_min'],.05),'ecc_min':max(settings['ecc_min'],.88)}
        puntos=[]
        for nombre,parte,suborden in preparado['_prepared_parts']:
            dx=cv2.Sobel(parte,cv2.CV_32F,1,0);dy=cv2.Sobel(parte,cv2.CV_32F,0,1)
            valores=np.linalg.eigvalsh([[np.mean(dx*dx),np.mean(dx*dy)],[np.mean(dx*dy),np.mean(dy*dy)]])
            if parte.std()<.015 or valores[0]<.01*valores[1]:continue
            observacion=localizar_parte_fisica(current,parte,suborden,estricto)
            if not observacion['valid']:
                alternativa,orden=preparado['_geometry_alternatives'][nombre]
                recuperada=localizar_parte_fisica(current,alternativa,orden,estricto)
                if recuperada['valid']:
                    observacion={**recuperada,'corner_fraction':.5}
            puntos.append({'corner':nombre,**observacion})
        if resultado['valid'] and not any(p['valid'] for p in puntos):
            # Count the whole 2D physical region once, only when no subpart is
            # usable. Overlapping whole/part observations never add votes.
            puntos.append({'corner':'whole','valid':True,'quality':resultado['quality'],
                           'reference_center':resultado['reference_center'],
                           'current_center':resultado['current_center'],
                           'measurement_source':'full_physical_template'})
        resultado['landmarks']=puntos
    return resultado

def localizar_referencia(current,template,anchor,settings):
    tipo=anchor.get('kind','perforation')
    if tipo=='film_edge':
        from .referencias_fisicas import localizar_borde
        return localizar_borde(current,template,anchor,settings)
    if tipo=='perforation' and anchor.get('contour_refinement_schema')==1:
        from .contorno_perforacion import localizar_con_contorno
        return localizar_con_contorno(current,template,anchor,settings)
    refinador=localizar_parte_fisica if settings.get('model')=='physical-auto' and tipo=='perforation' else localizar_completa
    completo=refinador(current,template,anchor,settings)
    completo['mode']='full_template'
    if anchor.get('partial_calibration'):
        completo.update(mode='calibrated_partial',rotation_eligible=False)
    if completo['valid'] or tipo!='perforation' or not settings.get('partial_enabled',True):return completo
    recuperado=localizar_parcial(current,template,anchor,settings)
    recuperado['full_failure']=completo['reason']
    return recuperado if recuperado['valid'] else {**completo,'partial_attempt':recuperado}

def localizar_parcial(current,template,anchor,settings):
    """Recover a translation from at least two distinct, agreeing visible corners.

    Each corner is a 2D observation; no guessed center from a clipped bounding box.
    The complete calibrated template remains the sole geometric reference.
    """
    h,w=template.shape;cw=max(12,round(w*.42));ch=max(12,round(h*.42))
    x,y,_,_=anchor['box'];partes=[]
    estricto={**settings,'template_score_min':settings['partial_score_min'],
            'peak_gap_min':max(settings['peak_gap_min'],.05),'ecc_min':max(settings['ecc_min'],.88)}
    if '_prepared_parts' in anchor:
        for nombre,plantilla,suborden in anchor['_prepared_parts']:
            partes.append({'corner':nombre,**localizar_completa(current,plantilla,suborden,estricto)})
    else:
        for nombre,ox,oy in [('tl',0,0),('tr',w-cw,0),('bl',0,h-ch),('br',w-cw,h-ch)]:
            if nombre not in anchor.get('visible_corners',['tl','tr','bl','br']):continue
            plantilla=template[oy:oy+ch,ox:ox+cw].copy()
            suborden={**anchor,'perforation_center':anchor.get('perforation_center',anchor['center']),
                 'box':[x+ox,y+oy,cw,ch],'center':[x+ox+cw/2,y+oy+ch/2]}
            observacion=localizar_completa(current,plantilla,suborden,estricto)
            partes.append({'corner':nombre,**observacion})
    buenos=[p for p in partes if p['valid']]
    resultado={'valid':False,'reason':'partial_insufficient_evidence','parts':partes}
    if len(buenos)<2:return resultado
    desplazamientos=np.array([p['displacement'] for p in buenos]);tolerancia=settings['partial_consensus_px']
    soporte=np.linalg.norm(desplazamientos[:,None]-desplazamientos[None,:],axis=2)<tolerancia
    elegido=soporte[np.argmax(soporte.sum(1))]
    if elegido.sum()<2 or (len(buenos)>2 and elegido.sum()<=len(buenos)/2):return {**resultado,'reason':'partial_corners_disagree'}
    selected=[p for p,conservar in zip(buenos,elegido) if conservar]
    # Two corners must span a meaningful part of the original template.
    puntos=np.array([p['reference_center'] for p in selected])
    if np.linalg.norm(np.ptp(puntos,axis=0))<.4*min(w,h):return resultado
    desplazamiento=np.median(desplazamientos[elegido],axis=0)
    return {**resultado,'valid':True,'reason':'partial_corner_consensus','mode':'partial',
            'reference_center':anchor['center'],'current_center':(np.array(anchor['center'])+desplazamiento).tolist(),
            'displacement':desplazamiento.tolist(),'quality':float(min(p['quality'] for p in selected)),
            'supporting_corners':[p['corner'] for p in selected],'rotation_eligible':False}

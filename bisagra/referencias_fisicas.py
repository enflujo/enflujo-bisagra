"""Explicit physical patches and film edges with honest observability."""
import cv2,numpy as np
from .detectores import region_pixeles

def calibrar_referencia_fisica(g,anchor):
    if not anchor.get('physical_verified',False):
        raise ValueError('Las referencias adicionales requieren verificación física explícita; el borde de la ventanilla no es el de la película')
    tipo=anchor['kind']
    zona=anchor.get('template_roi',anchor['roi'])
    x,y,ex,ey=region_pixeles(zona,g.shape)
    sx,sy,se,be=region_pixeles(anchor['roi'],g.shape)
    if not(sx<=x<ex<=se and sy<=y<ey<=be):raise ValueError('La plantilla debe estar dentro de la zona de búsqueda')
    patch=g[y:ey,x:ex].copy()
    if min(patch.shape)<8 or float(patch.std())<.015:raise ValueError('La región física no tiene suficiente contraste')
    if tipo=='physical_patch':
        if 'template_roi' not in anchor:raise ValueError('La región física requiere una plantilla dentro de su zona de búsqueda')
        dx=cv2.Sobel(patch,cv2.CV_32F,1,0);dy=cv2.Sobel(patch,cv2.CV_32F,0,1)
        autovalores=np.linalg.eigvalsh([[np.mean(dx*dx),np.mean(dx*dy)],[np.mean(dx*dy),np.mean(dy*dy)]])
        if autovalores[0]<.01*autovalores[1]:raise ValueError('La región solo observa un eje; configura una referencia de borde de película')
        if anchor.get('polarity','bright')=='dark':patch=1-patch
    elif tipo!='film_edge':raise ValueError('Referencia física desconocida')
    return {**anchor,'box':[x,y,ex-x,ey-y],'center':[(x+ex)/2,(y+ey)/2]},patch

def perfil_borde(patch,axis):
    # Median suppresses isolated scratches; an edge must span most of the ROI.
    v=np.median(patch,axis=0 if axis=='x' else 1).astype(np.float32)
    suavizado=cv2.GaussianBlur(v.reshape(1,-1),(5,1),.8).ravel()
    return np.gradient(suavizado)

def localizar_borde(current,template,anchor,settings):
    x,y,ex,ey=region_pixeles(anchor['roi'],current.shape)
    patch=current[y:ey,x:ex]
    axis=anchor['normal_axis'];a=perfil_borde(template,axis);b=perfil_borde(patch,axis)
    mostrar_error={'valid':False,'reason':'edge_unreliable','kind':'film_edge','observed_axes':[axis]}
    if len(a)!=len(b) or max(np.max(np.abs(a)),np.max(np.abs(b)))<.015:return mostrar_error
    radio=min(round(len(a)*.3),settings['edge_search_px']);retardos=np.arange(-radio,radio+1);puntuaciones=[]
    for retardo in retardos:
        if retardo>=0:u=a[:len(a)-retardo];v=b[retardo:]
        else:u=a[-retardo:];v=b[:len(b)+retardo]
        norma=np.linalg.norm(u)*np.linalg.norm(v)
        puntuaciones.append(float(np.dot(u,v)/norma) if norma>1e-8 else -1.)
    puntuaciones=np.array(puntuaciones);indice=int(np.argmax(puntuaciones));mejor=float(puntuaciones[indice])
    otra=puntuaciones.copy();otra[max(0,indice-3):indice+4]=-1
    separacion=mejor-float(otra.max())
    if indice in (0,len(puntuaciones)-1) or mejor<settings['edge_score_min'] or separacion<settings['peak_gap_min']:return {**mostrar_error,'score':mejor,'peak_gap':separacion}
    izquierda,central,derecha=puntuaciones[indice-1:indice+2];denominador=izquierda-2*central+derecha
    desfase=.5*(izquierda-derecha)/denominador if abs(denominador)>1e-8 else 0
    desplazamiento=float(retardos[indice]+np.clip(desfase,-.5,.5))
    return {'valid':True,'reason':'physical_edge','kind':'film_edge','observed_axes':[axis],
            'normal_axis':axis,'correction':-desplazamiento,'quality':mejor,'peak_gap':separacion}

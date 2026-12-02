from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import os, json, time, subprocess, shutil, threading
import cv2, numpy as np
from bisagra.entrada_salida import inventario, leer_analisis, guardar_json_atomico, destino_seguro, digest, huella_archivo
from bisagra.detectores import calibrar_referencia, locate, lado_recortado, lados_recortados
from bisagra.geometria import fit, convertir_resultado, diagnostico_contenido
from bisagra.perfiles import PREDETERMINADOS
from bisagra.proceso import calibrar, cargar_calibracion, registros
from bisagra.segmentacion import segmentar_registros

OCULTO=getattr(subprocess,'CREATE_NO_WINDOW',0)

def hardware():
    gpu='No detectada';codificador='libx264'
    try:
        gpu=subprocess.check_output(['nvidia-smi','--query-gpu=name,memory.total','--format=csv,noheader'],creationflags=OCULTO,timeout=5).decode().strip()
    except (OSError,subprocess.SubprocessError):pass
    ffmpeg=shutil.which('ffmpeg')
    if ffmpeg:
        try:
            prueba=subprocess.run([ffmpeg,'-v','error','-f','lavfi','-i','color=size=256x256:rate=24','-frames:v','2','-c:v','h264_nvenc','-f','null','-'],capture_output=True,creationflags=OCULTO,timeout=15)
            if prueba.returncode==0:codificador='h264_nvenc'
        except (OSError,subprocess.SubprocessError):pass
    return {'logical_cpus':os.cpu_count() or 1,'gpu':gpu,'encoder':codificador,'ffmpeg':ffmpeg,
            'recommended_workers':min(8,max(1,(os.cpu_count() or 2)//2))}

def comprobar_cancelacion(cancel):
    if cancel.is_set():raise InterruptedError('Trabajo detenido; los bloques terminados permanecen guardados.')

def leer_verificado(root,entry,width=1200):
    path=Path(root)/entry['name'];s=path.stat()
    if s.st_size!=entry['size'] or s.st_mtime_ns!=entry['mtime_ns']:raise ValueError('El original cambió: '+entry['name'])
    resultado=leer_analisis(path,width);s=path.stat()
    if s.st_size!=entry['size'] or s.st_mtime_ns!=entry['mtime_ns']:raise ValueError('El original cambió al leerlo: '+entry['name'])
    return resultado

def leer_preparado(root,entry,width=1200,preparacion=None):
    from bisagra.preparacion import preparar_imagen
    g,meta=leer_verificado(root,entry,width)
    return preparar_imagen(g,preparacion),meta


def validar_zonas_fisicas(zonas):
    """Zonas declaradas por el operador; vacías nunca significan toda la imagen."""
    if zonas is None:return None
    if not isinstance(zonas,(list,tuple)) or not 1<=len(zonas)<=16:
        raise ValueError('Dibuja entre una y dieciséis zonas sobre el soporte físico.')
    resultado=[]
    for zona in zonas:
        if not isinstance(zona,(list,tuple)) or len(zona)!=4:
            raise ValueError('Cada zona física necesita cuatro coordenadas normalizadas.')
        try:valores=np.array(zona,dtype=float)
        except (ValueError,TypeError):raise ValueError('Coordenadas de zona física inválidas.') from None
        if not np.isfinite(valores).all():raise ValueError('Coordenadas de zona física inválidas.')
        x0,y0,x1,y1=valores
        if not 0<=x0<x1<=1 or not 0<=y0<y1<=1:
            raise ValueError('La zona física debe quedar dentro del fotograma.')
        resultado.append(valores.tolist())
    return resultado


def candidatas(g,film_format,zonas_fisicas=None):
    """Proposals only: shape and location are not proof of a physical reference."""
    zonas_fisicas=validar_zonas_fisicas(zonas_fisicas)
    H,W=g.shape;vistas=[];resultado=[]
    for polaridad in ['bright','dark']:
        imagen=g if polaridad=='bright' else 1-g
        lo,hi=np.percentile(imagen,[5,99.8])
        if hi-lo<.05:continue
        for nivel in [.5,.65,.8,.35,.7,.75,.85,.9,.95]:
            mascara=np.uint8(imagen>lo+(hi-lo)*nivel)*255
            contornos,_=cv2.findContours(mascara,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
            for c in contornos:
                x,y,w,h=cv2.boundingRect(c);cx=x+w/2;cy=y+h/2
                if min(w,h)<12 or not .2<w/h<5 or cv2.contourArea(c)<.75*w*h:continue
                if w*h>.09*W*H:continue
                lados=lados_recortados(x,y,w,h,g.shape)
                if len(lados)>2 or {'left','right'}<=set(lados) or {'top','bottom'}<=set(lados):continue
                alcance=None
                if zonas_fisicas is not None:
                    # Buscar contornos en la imagen intacta: cortar o enmascarar
                    # la zona fabricaría esquinas en su límite.
                    alcance=next((z for z in zonas_fisicas if
                        x>=z[0]*W and y>=z[1]*H and x+w<=z[2]*W and y+h<=z[3]*H),None)
                    if alcance is None:continue
                elif not(cx<.24*W or cx>.76*W or cy<.18*H or cy>.82*H or (film_format=='9.5mm' and .4*W<cx<.6*W)):
                    continue
                if any(np.hypot(cx-a,cy-b)<.3*min(w,h) for a,b in vistas):continue
                margen_x=max(18,w*.7);margen_y=max(18,h*.65)
                zona=[max(0,(x-margen_x)/W),max(0,(y-margen_y)/H),min(1,(x+w+margen_x)/W),min(1,(y+h+margen_y)/H)]
                a={'id':f'auto_{len(resultado)+1}','kind':'perforation','polarity':polaridad,'roi':zona,'search_halo':True}
                if alcance is not None:
                    # La zona selecciona el contorno en la referencia; no recorta
                    # su contexto de calibración ni limita su movimiento posterior.
                    # Usar search_roi aquí desactivaría también la recuperación
                    # de saltos de transporte que conserva el detector automático.
                    a['physical_search_zone']=alcance
                try:informacion,plantilla=calibrar_referencia(g,a)
                except ValueError:continue
                # A broad ROI must not silently calibrate a different nearby hole.
                if informacion.get('partial_calibration'):
                    vx,vy,vw,vh=informacion['visible_hole_box'];centro=(vx+vw/2,vy+vh/2)
                else:centro=informacion['center']
                if np.hypot(cx-centro[0],cy-centro[1])>.3*min(w,h):continue
                if any(np.hypot(centro[0]-vx,centro[1]-vy)<.3*min(w,h) for vx,vy in vistas):continue
                vistas.append(tuple(centro));resultado.append((a,informacion,plantilla))
                if len(resultado)>=16:return resultado
    return resultado

def indices_muestra(start,count,reference_index=None):
    if reference_index is None:
        return np.unique(np.linspace(start,start+count-1,min(12,count),dtype=int)).tolist()
    amplitud=min(count,48)
    inicio=max(start,min(reference_index-amplitud//2,start+count-amplitud))
    return sorted(set(np.linspace(inicio,inicio+amplitud-1,min(11,amplitud),dtype=int).tolist()+[reference_index]))


def preparar_referencias_manuales(root,film_format,reference_index,preparacion,progress,cancel):
    """Prepara la calibración manual sin exigir ninguna detección automática."""
    files=inventario(root)
    if len(files)<3:raise ValueError('Selecciona al menos 3 fotogramas dentro de la secuencia.')
    if not 0<=reference_index<len(files):raise ValueError('Fotograma de referencia fuera de la secuencia.')
    comprobar_cancelacion(cancel)
    g,meta=leer_preparado(root,files[reference_index],preparacion=preparacion)
    comprobar_cancelacion(cancel)
    return {'root':str(Path(root).resolve()),'files':files,'reference_index':reference_index,
            'proposals':[],'image':g,'meta':meta,'preparacion_imagen':preparacion,
            'sample_indices':indices_muestra(0,len(files),reference_index),'format':film_format,
            'start':0,'count':len(files),'reference_chosen':True}


def detectar(root,start,count,film_format,workers,progress,cancel,reference_index=None,preparacion=None,
             zonas_fisicas=None,comparar_vecinos=False):
    cv2.setNumThreads(1)
    zonas_fisicas=validar_zonas_fisicas(zonas_fisicas)
    if not isinstance(comparar_vecinos,bool):raise ValueError('La comparación de referencias debe estar activada o desactivada.')
    comprobar_cancelacion(cancel)
    files=inventario(root)
    if count is None:start,count=0,len(files)
    if start<0 or count<3 or start+count>len(files):raise ValueError('Selecciona al menos 3 fotogramas dentro de la secuencia.')
    if reference_index is not None:
        if not start<=reference_index<start+count:raise ValueError('El fotograma de referencia debe pertenecer al intervalo seleccionado.')
        # Validate the user's reference locally; a splice far away must not prevent calibration.
    # Tres opciones como máximo. La referencia solicitada gana los empates;
    # una mejor vecina se muestra y se registra, nunca se sustituye en silencio.
    referencias=[reference_index] if reference_index is not None else None
    if referencias is not None and comparar_vecinos:
        referencias += [i for i in (reference_index-1,reference_index+1) if start<=i<start+count]
    indices=indices_muestra(start,count,reference_index)
    if referencias is not None:indices=sorted(set(indices+referencias))
    def read(i):comprobar_cancelacion(cancel);return i,leer_preparado(root,files[i],preparacion=preparacion)
    with ThreadPoolExecutor(max_workers=workers) as grupo_tareas:muestras=dict(grupo_tareas.map(read,indices))
    mejor=None;ajustes={**PREDETERMINADOS,'model':'physical-auto'}
    # Test several possible references, not necessarily the first damaged frame.
    referencias=referencias if referencias is not None else list(dict.fromkeys(indices[:3]+indices[-2:]))
    comparacion=[]
    for n,i in enumerate(referencias):
        comprobar_cancelacion(cancel);g,metadatos=muestras[i];propuestas=[]
        for referencia,informacion,plantilla in candidatas(g,film_format,zonas_fisicas):
            comprobar_cancelacion(cancel)
            obs=[locate(s[0],plantilla,informacion,ajustes) if s[0].shape==g.shape else {'valid':False} for s in muestras.values()]
            validos=[o for o in obs if o['valid']];cobertura=len(validos)/len(muestras)
            if cobertura<.75:continue
            propuestas.append({'anchor':referencia,'calibration':informacion,'coverage':cobertura,'quality':float(np.median([o['quality'] for o in validos])),
                              'observations':obs})
        propuestas.sort(key=lambda a:(a['coverage'],a['quality']),reverse=True)
        # Distinct anchors must support one common translation on most sampled frames.
        selected=[]
        for p in propuestas:
            if not selected:selected.append(p);continue
            pares=[(a,b) for a,b in zip(selected[0]['observations'],p['observations']) if a['valid'] and b['valid']]
            acuerdos=[fit([a,b],g.shape,ajustes) for a,b in pares]
            if acuerdos and np.mean([r['status']=='accepted' and r.get('inlier_anchors')==[0,1] for r in acuerdos])>=.75:selected.append(p)
        puntuacion=(sum(p['coverage'] for p in selected[:8]),len(selected))
        comparacion.append({'index':i,'repeatable_references':len(selected[:8]),'coverage_sum':float(puntuacion[0])})
        if selected and (mejor is None or puntuacion>mejor[0]):mejor=(puntuacion,i,selected[:8],g,metadatos)
        progress(round((n+1)/len(referencias)*100),'Comprobando perforaciones del fotograma de referencia…')
    if mejor is None:raise ValueError('No se encontraron referencias físicas suficientemente repetibles. Puedes dibujar los recuadros sobre las perforaciones en Fuente o probar otro fotograma con contorno que observe ambos ejes, aunque esté cortado por el sensor. No se utilizará la escena como sustituto.')
    _,index,selected,g,metadatos=mejor
    for p in selected:p.pop('observations')
    from .previsualizacion import vista_original
    imagen_visor,_=vista_original(root,files[index],g.shape[1],leer_verificado)
    return {'root':str(Path(root).resolve()),'files':files,'reference_index':index,'proposals':selected,'image':g,'meta':metadatos,
            'display_image':imagen_visor,'preparacion_imagen':preparacion,
            'sample_indices':indices,'format':film_format,'start':start,'count':count,'reference_chosen':reference_index is not None,
            'reference_selection':{'requested_index':reference_index,'selected_index':index,
                'compare_neighbors':comparar_vecinos,'physical_zones':zonas_fisicas,'trials':comparacion}}

def validar_ediciones(proposal,progress,cancel):
    """Valida una copia; los recuadros del usuario se conservan si falla."""
    import copy
    actualizado=copy.deepcopy(proposal)
    pendientes=[i for i,p in enumerate(actualizado['proposals']) if p.get('manual_pending')]
    for i in pendientes:
        comprobar_cancelacion(cancel)
        referencia=actualizado['proposals'][i]['anchor']
        if 'polarity' not in referencia:
            errores=[]
            for polaridad in ('bright','dark'):
                try:
                    calibrar_referencia(actualizado['image'],{**referencia,'polarity':polaridad})
                    referencia['polarity']=polaridad;break
                except ValueError as error:errores.append(str(error))
            else:raise ValueError(f'Referencia {i+1}: no se encuentra una perforación en el recuadro. Ajusta sus esquinas e inténtalo de nuevo. '+errores[-1])
    for n,i in enumerate(pendientes):
        try:
            actualizado=revalidar_region(actualizado,i,actualizado['proposals'][i]['anchor']['roi'],
                lambda porcentaje,texto:progress(round((n+porcentaje/100)*100/len(pendientes)),texto),cancel)
        except ValueError as error:
            raise ValueError(f'Referencia {i+1}: {error} Los recuadros editados se conservan para que puedas corregirlos.') from error
    return actualizado


def revalidar_region(proposal,indice,region,progress,cancel):
    """Recalibra una zona y exige la misma cobertura y consenso que la detección."""
    import copy
    actualizado=copy.deepcopy(proposal)
    original=actualizado['proposals'][indice]
    referencia={**original['anchor'],'roi':region}
    informacion,plantilla=calibrar_referencia(actualizado['image'],referencia)
    observaciones=[];muestras=[];ajustes={**PREDETERMINADOS,'model':'physical-auto'}
    for n,i in enumerate(actualizado['sample_indices']):
        comprobar_cancelacion(cancel)
        imagen,_=leer_preparado(actualizado['root'],actualizado['files'][i],preparacion=actualizado.get('preparacion_imagen'));muestras.append(imagen)
        observaciones.append(locate(imagen,plantilla,informacion,ajustes) if imagen.shape==actualizado['image'].shape else {'valid':False})
        progress(round((n+1)*100/len(actualizado['sample_indices'])),'Comprobando la zona ajustada en las muestras…')
    validos=[o for o in observaciones if o['valid']]
    cobertura=len(validos)/len(observaciones)
    if cobertura<.75:raise ValueError('La zona ajustada no se reconoce en al menos el 75 % de las muestras. Se conserva la referencia anterior.')
    for j,otra in enumerate(actualizado['proposals']):
        if j==indice:continue
        otra_informacion,otra_plantilla=calibrar_referencia(actualizado['image'],otra['anchor'])
        otra_obs=[locate(imagen,otra_plantilla,otra_informacion,ajustes) if imagen.shape==actualizado['image'].shape else {'valid':False} for imagen in muestras]
        pares=[(a,b) for a,b in zip(observaciones,otra_obs) if a['valid'] and b['valid']]
        acuerdos=[fit([a,b],actualizado['image'].shape,ajustes) for a,b in pares]
        if not acuerdos or np.mean([r['status']=='accepted' and r.get('inlier_anchors')==[0,1] for r in acuerdos])<.75:
            raise ValueError('La zona ajustada no coincide con el movimiento de las otras referencias. Se conserva la referencia anterior.')
    actualizado['proposals'][indice]={'anchor':referencia,'calibration':informacion,'coverage':cobertura,'quality':float(np.median([o['quality'] for o in validos])),'observations':observaciones}
    if 'display_roi' in original:actualizado['proposals'][indice]['display_roi']=original['display_roi']
    return actualizado


def informacion_secuencia(root):
    files=inventario(root)
    return {'root':str(Path(root).resolve()),'files':files}

def bloques_referencia(start,count,reference,block_size=32):
    """Visit reference first, then earlier blocks, then later; persist chronological blocks."""
    if count<1:raise ValueError('El intervalo debe incluir al menos un fotograma.')
    reference=max(start,min(reference,start+count-1))
    pivote=(reference-start)//block_size;total=(count+block_size-1)//block_size
    for bloque in [pivote,*range(pivote-1,-1,-1),*range(pivote+1,total)]:
        lo=start+bloque*block_size;hi=min(start+count,lo+block_size)
        if bloque==pivote:indices=list(range(reference,lo-1,-1))+list(range(reference+1,hi))
        elif bloque<pivote:indices=list(range(hi-1,lo-1,-1))
        else:indices=list(range(lo,hi))
        yield bloque,indices

def par_comparativo(g,row,shape):
    # The public helper still accepts legacy monochrome diagnostics. Viewers
    # supply BGR display pixels, never the image prepared for measurement.
    antes=cv2.cvtColor(np.uint8(np.clip(g,0,1)**(1/2.2)*255),cv2.COLOR_GRAY2BGR) if g.ndim==2 else g
    despues=cv2.warpAffine(antes,np.asarray(row['matrix'],np.float32)[:2],(shape[1],shape[0]),flags=cv2.INTER_LANCZOS4) if row['status']=='accepted' else antes
    w=720;h=round(shape[0]*w/shape[1]/2)*2
    pair=np.concatenate([cv2.resize(antes,(w,h)),cv2.resize(despues,(w,h))],axis=1)
    pair=cv2.copyMakeBorder(pair,36,0,0,0,cv2.BORDER_CONSTANT,value=(15,20,24))
    cv2.putText(pair,'ORIGINAL | '+row['source']['name'],(12,25),cv2.FONT_HERSHEY_SIMPLEX,.5,(230,230,230),1)
    etiqueta='ESTABILIZADO' if row['status']=='accepted' else 'SIN CORRECCION - REVISAR'
    cv2.putText(pair,etiqueta,(w+12,25),cv2.FONT_HERSHEY_SIMPLEX,.5,(120,230,180) if row['status']=='accepted' else (80,160,255),1)
    return pair

class Video:
    def __init__(self,path,shape,fps,hw,cancel=None,timeout=60):
        if not hw['ffmpeg']:raise ValueError('FFmpeg no está disponible para generar la previsualización.')
        self.path=Path(path);self.log=self.path.with_suffix('.log').open('wb')
        codec=['-c:v',hw['encoder']]+(['-preset','p4','-cq','20'] if hw['encoder']=='h264_nvenc' else ['-preset','fast','-crf','20','-threads','4'])
        self.process=subprocess.Popen([hw['ffmpeg'],'-y','-v','error','-f','rawvideo','-pix_fmt','bgr24','-s',f'{shape[1]}x{shape[0]}','-r',str(fps),'-i','pipe:0','-an',*codec,'-pix_fmt','yuv420p','-movflags','+faststart',str(path)],stdin=subprocess.PIPE,stderr=self.log,stdout=subprocess.DEVNULL,creationflags=OCULTO)
        self.cancel=cancel;self.timeout=timeout;self.activity=time.monotonic();self.stopped=threading.Event();self.timed_out=False;self.closed=False
        def watch():
            while not self.stopped.wait(.1):
                if self.process.poll() is not None:return
                if (self.cancel is not None and self.cancel.is_set()) or time.monotonic()-self.activity>self.timeout:
                    self.timed_out=not(self.cancel is not None and self.cancel.is_set());self.process.kill();return
        self.watchdog=threading.Thread(target=watch,daemon=True);self.watchdog.start()
    def write(self,pair):
        try:self.process.stdin.write(pair.tobytes());self.activity=time.monotonic()
        except (BrokenPipeError,OSError):
            if self.cancel is not None:comprobar_cancelacion(self.cancel)
            raise RuntimeError('El codificador de la comparación se detuvo. Las matrices permanecen guardadas.')
    def close(self,abort=False):
        if self.closed:return
        self.closed=True
        if abort:self.process.terminate()
        self.activity=time.monotonic()
        try:
            try:self.process.stdin.close()
            except (BrokenPipeError,OSError):pass
            try:codigo=self.process.wait(timeout=self.timeout)
            except subprocess.TimeoutExpired:
                self.timed_out=True;self.process.kill();self.process.wait();codigo=-1
        finally:self.stopped.set();self.watchdog.join(timeout=2);self.log.close()
        if not abort:
            if self.cancel is not None:comprobar_cancelacion(self.cancel)
            if self.timed_out:raise RuntimeError('FFmpeg no respondió al codificar la comparación. Las medidas están guardadas; puedes continuar sin vídeo y preparar la comparación en CPU.')
            if codigo:raise RuntimeError('Falló la comparación. Consulta '+str(self.path.with_suffix('.log')))

def analizar_fotograma(args):
    root,entry,ordinal,cal,perfil,reference,plantillas,cancel=args[:8];make_preview=args[8] if len(args)>8 else True
    comprobar_cancelacion(cancel);instante=time.perf_counter();g,metadatos=leer_preparado(root,entry,perfil['settings']['max_width'],perfil.get('preparacion_imagen'))
    lectura_segundos=time.perf_counter()-instante;registro_instante=time.perf_counter();diagnostico_segundos=0
    row={'ordinal':ordinal,'source':entry,'metadata':metadatos,'status':'review','reason':'geometry_changed_requires_new_capture_calibration',
         'matrix':None,'matrix_source_to_reference_original':None,'warnings':[]}
    if metadatos['original_shape']==cal['reference_meta']['original_shape'] and g.shape==reference.shape:
        observaciones=[locate(g,p,a,perfil['settings']) for p,a in zip(plantillas,cal.get('_prepared_anchors',cal['anchors']))]
        row.update(convertir_resultado(fit(observaciones,g.shape,perfil['settings']),observaciones,metadatos,cal['reference_meta']));row['anchors']=observaciones
        diagnostico_instante=time.perf_counter()
        row['content']=diagnostico_contenido(reference,g,perfil['settings']['content_roi'])
        diagnostico_segundos=time.perf_counter()-diagnostico_instante
    registro_segundos=time.perf_counter()-registro_instante-diagnostico_segundos;previsualizacion_instante=time.perf_counter()
    from .previsualizacion import par_original
    pair=par_original(root,row,reference.shape) if make_preview else None
    row['timings']={'read':lectura_segundos,'registration':registro_segundos,'diagnostic':diagnostico_segundos,'preview':time.perf_counter()-previsualizacion_instante}
    row['seconds']=time.perf_counter()-instante
    return row,pair

def run(proposal,selected,output,workers,fps,hw,progress,cancel,make_preview=True,live_preview=False):
    from .estabilizacion import iniciar_trabajo
    return iniciar_trabajo(proposal,selected,output,workers,fps,hw,progress,cancel,make_preview,live_preview)


def abrir_trabajo(path):
    from .estabilizacion import abrir_estado
    return abrir_estado(path)

from pathlib import Path
import json,time,platform
import numpy as np,cv2
from . import __version__
from .entrada_salida import leer_analisis,inventario,digest,huella_archivo,guardar_json_atomico,destino_seguro
from .perfiles import validate
from .detectores import calibrar_referencia,locate,lados_ancla
from .geometria import fit,convertir_resultado,diagnostico_contenido

def calibrar(source,profile,output):
    source=Path(source).resolve();output=destino_seguro(output,source.parent)
    if output.exists():raise FileExistsError('Usa una carpeta nueva para la calibración')
    profile=validate(profile);g,metadatos=leer_analisis(source,profile['settings']['max_width'],profile.get('preparacion_imagen'))
    referencias=[];plantillas={}
    for i,anchor in enumerate(profile['anchors']):
        informacion,plantilla=calibrar_referencia(g,anchor);referencias.append(informacion);plantillas[f'a{i}']=plantilla
        referencias_fisicas=profile.get('physical',{});captura=profile.get('capture',{})
        if informacion.get('kind','perforation')=='perforation' and referencias_fisicas.get('perforation_mm') and captura.get('pixels_per_mm'):
            tamano=np.array(referencias_fisicas['perforation_mm'],dtype=float)
            if captura.get('film_axis','y')=='x':tamano=tamano[::-1]
            escala=np.diag(np.asarray(metadatos['analysis_to_original']))[:2]
            esperado=tamano*captura['pixels_per_mm']/escala
            errores=np.abs(np.array(informacion['hole_size'])/esperado-1)
            # A clipped dimension is only a visible extent, not the physical size.
            if informacion.get('partial_calibration'):
                ejes_recortados={0 if lado in ('left','right') else 1 for lado in lados_ancla(informacion)}
                errores=np.delete(errores,sorted(ejes_recortados))
            if errores.size:
                error=float(np.max(errores))
                if error>captura.get('dimension_tolerance_fraction',.15):raise ValueError(f'{anchor["id"]}: la calibración física no coincide con el tamaño observado')
                informacion['physical_size_relative_error']=error
            else:informacion['physical_size_validation']='both_dimensions_clipped_not_observable'
    # Complete calculation before creating the calibration artifact.
    output.mkdir(parents=True);np.savez_compressed(output/'templates.npz',reference=g,**plantillas)
    calibracion={'schema':1,'engine_version':__version__,'profile':profile,'reference_file':str(source),'reference_sha256':huella_archivo(source),'reference_meta':metadatos,'anchors':referencias,'templates_sha256':huella_archivo(output/'templates.npz')}
    guardar_json_atomico(output/'calibration.json',calibracion)
    dibujo=cv2.cvtColor(np.uint8(g**(1/2.2)*255),cv2.COLOR_GRAY2BGR)
    for a in referencias:
        x,y,w,h=a['box'];cv2.rectangle(dibujo,(x,y),(x+w,y+h),(0,255,0),2);cv2.putText(dibujo,a['id'],(x,max(20,y-5)),cv2.FONT_HERSHEY_SIMPLEX,.5,(0,255,0),1)
    cv2.imwrite(str(output/'anchors.png'),dibujo)
    return calibracion

def cargar_calibracion(path):
    path=Path(path);datos=json.loads((path/'calibration.json').read_text(encoding='utf-8'))
    if huella_archivo(path/'templates.npz')!=datos['templates_sha256']:raise ValueError('Las plantillas de calibración cambiaron')
    profile=validate(datos['profile']);archivo=np.load(path/'templates.npz',allow_pickle=False)
    reference=archivo['reference'].copy();plantillas=[archivo[f'a{i}'].copy() for i in range(len(datos['anchors']))];archivo.close()
    return datos,profile,reference,plantillas

def analizar(root,calibration_path,output,start=0,count=None,step=1,resume=False):
    root=Path(root).resolve();output=destino_seguro(output,root)
    if start<0 or step<1 or (count is not None and count<1):raise ValueError('Selección inválida')
    calibracion,profile,reference,plantillas=cargar_calibracion(calibration_path);ajustes=profile['settings']
    todos_archivos=inventario(root);selected=todos_archivos[start::step]
    if count is not None:selected=selected[:count]
    if not selected:raise ValueError('La selección está vacía')
    huella_codigo=digest({p.name:huella_archivo(p) for p in Path(__file__).parent.glob('*.py')})
    especificacion={'engine_version':__version__,'engine_code_digest':huella_codigo,'source_root':str(root),'source_inventory_digest':digest(todos_archivos),'selection':{'start':start,'count':count,'step':step},'calibration':calibracion,'python':platform.python_version(),'opencv':cv2.__version__,'numpy':np.__version__}
    analisis_hash=digest(especificacion)
    if output.exists():
        if not resume:raise FileExistsError('Usa una carpeta nueva o --reanudar con las mismas entradas')
        old=json.loads((output/'run.json').read_text(encoding='utf-8'))
        if old['run_hash']!=analisis_hash:raise ValueError('No se puede reanudar: cambiaron la fuente, la calibración, el motor o los parámetros')
    else:output.mkdir(parents=True);guardar_json_atomico(output/'run.json',{'run_hash':analisis_hash,**especificacion})
    total=0;aceptados=0;revision=0;previous=None;tamano_bloque=32;iniciado=time.perf_counter()
    for indice_bloque,base in enumerate(range(0,len(selected),tamano_bloque)):
        destino=output/f'batch_{indice_bloque:06d}.json'
        if destino.exists():
            registros=json.loads(destino.read_text(encoding='utf-8'))
        else:
            registros=[]
            for desfase,entrada in enumerate(selected[base:base+tamano_bloque]):
                path=root/entrada['name'];instante=time.perf_counter()
                registro={'ordinal':start+(base+desfase)*step,'source':entrada,'status':'review','matrix_source_to_reference_original':None,'warnings':[]}
                try:
                    antes=path.stat()
                    if antes.st_size!=entrada['size'] or antes.st_mtime_ns!=entrada['mtime_ns']:raise ValueError('El original cambió durante el análisis')
                    g,metadatos=leer_analisis(path,ajustes['max_width'],profile.get('preparacion_imagen'));registro['metadata']=metadatos
                    despues=path.stat()
                    if despues.st_size!=entrada['size'] or despues.st_mtime_ns!=entrada['mtime_ns']:raise ValueError('El original cambió durante la lectura')
                    if metadatos['original_shape']!=calibracion['reference_meta']['original_shape'] or g.shape!=reference.shape:
                        registro['reason']='geometry_changed_requires_new_capture_calibration'
                    else:
                        observaciones=[locate(g,plantilla,anchor,ajustes) for plantilla,anchor in zip(plantillas,calibracion['anchors'])]
                        resultado=convertir_resultado(fit(observaciones,g.shape,ajustes),observaciones,metadatos,calibracion['reference_meta']);registro.update(resultado);registro['anchors']=observaciones
                        registro['content']=diagnostico_contenido(reference,g,ajustes['content_roi'])
                        if resultado['status']=='accepted':
                            M=np.asarray(resultado['matrix'])
                            if previous is not None and np.linalg.norm(M[:2,2]-previous)>ajustes['temporal_jump_warning_fraction']*np.hypot(*g.shape):registro['warnings'].append('large_physical_jump_verify_segment')
                            previous=M[:2,2]
                except (ValueError,RuntimeError,OSError,cv2.error) as error:
                    registro.update(status='review',reason='reader_or_estimator_error',error=str(error),matrix=None,matrix_source_to_reference_original=None)
                registro['seconds']=time.perf_counter()-instante;registros.append(registro)
            guardar_json_atomico(destino,registros)
        for registro in registros:
            total+=1;aceptados+=registro['status']=='accepted';revision+=registro['status']!='accepted'
            if registro.get('matrix') is not None:previous=np.asarray(registro['matrix'])[:2,2]
        guardar_json_atomico(output/'progress.json',{'processed':total,'selected':len(selected),'accepted':aceptados,'review':revision,'complete':total==len(selected),'elapsed_this_invocation_seconds':time.perf_counter()-iniciado})
        print(json.dumps({'processed':total,'selected':len(selected),'accepted':aceptados,'review':revision}),flush=True)
    from .segmentacion import segmentar_analisis
    segmentar_analisis(output)
    return {'processed':total,'accepted':aceptados,'review':revision}

def registros(run):
    for bloque in sorted(Path(run).glob('batch_*.json')):
        yield from json.loads(bloque.read_text(encoding='utf-8'))

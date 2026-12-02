from pathlib import Path
import json
import numpy as np,cv2
from .entrada_salida import destino_seguro,leer_analisis,rgb16,guardar_json_atomico
from .proceso import registros
from .revision import cargar_correcciones

def representacion(run,output,format='preview',limit=None,overrides=None):
    run=Path(run);especificacion=json.loads((run/'run.json').read_text(encoding='utf-8'));raiz=Path(especificacion['source_root']);output=destino_seguro(output,raiz)
    if output.exists():raise FileExistsError('La generación de imágenes requiere un destino nuevo')
    if format not in ['preview','png16','tiff16']:raise ValueError('Indica el formato de salida')
    decisions=cargar_correcciones(overrides,especificacion)
    output.mkdir(parents=True);log=[]
    for i,record in enumerate(registros(run)):
        if limit is not None and i>=limit:break
        ruta=raiz/record['source']['name'];atributos=ruta.stat()
        if atributos.st_size!=record['source']['size'] or atributos.st_mtime_ns!=record['source']['mtime_ns']:raise ValueError(f'El original cambió: {ruta}')
        if ruta.name in decisions:
            decision=decisions[ruta.name]
            if decision['source']!=record['source']:raise ValueError('El original no coincide con la decisión manual')
            record={**record,'status':'accepted','manual_review':decision,'matrix_source_to_reference_original':decision['matrix']}
            R=np.asarray(especificacion['calibration']['reference_meta']['analysis_to_original']);S=np.asarray(record['metadata']['analysis_to_original'])
            record['matrix']=(np.linalg.inv(R)@np.asarray(decision['matrix'])@S).tolist()
        entrada={'source':str(ruta),'status':record['status']}
        if 'manual_review' in record:entrada['manual_review']=record['manual_review']
        if record['status']!='accepted' and format!='preview':
            entrada['rendered']=False;entrada['reason']='rejected_estimate';log.append(entrada);continue
        if format=='preview':
            imagen,metadatos=leer_analisis(ruta,especificacion['calibration']['profile']['settings']['max_width'],especificacion['calibration']['profile'].get('preparacion_imagen'))
            if record['status']=='accepted':
                M=np.asarray(record['matrix']);imagen=cv2.warpAffine(imagen,M[:2],(imagen.shape[1],imagen.shape[0]),flags=cv2.INTER_LINEAR)
            imagen=np.uint8(np.clip(imagen,0,1)**(1/2.2)*255)
            imagen=cv2.cvtColor(imagen,cv2.COLOR_GRAY2BGR)
            cv2.putText(imagen,'ACCEPTED' if record['status']=='accepted' else 'REVIEW - UNCORRECTED',(15,30),cv2.FONT_HERSHEY_SIMPLEX,.7,(0,255,0) if record['status']=='accepted' else (0,0,255),2)
            nombre=f'{i:06d}_{ruta.stem}.jpg';description='8-bit diagnostic; no production color management'
        else:
            imagen,description=rgb16(ruta);M=np.asarray(record['matrix_source_to_reference_original'])
            H,W=especificacion['calibration']['reference_meta']['original_shape']
            imagen=cv2.warpAffine(imagen,M[:2],(W,H),flags=cv2.INTER_LANCZOS4,borderMode=cv2.BORDER_CONSTANT)
            nombre=f'{i:06d}_{ruta.stem}'+('.png' if format=='png16' else '.tiff')
        if not cv2.imwrite(str(output/nombre),imagen):raise IOError('Image write failed')
        entrada.update(rendered=True,file=nombre,encoding=description,dtype=str(imagen.dtype),shape=list(imagen.shape));log.append(entrada)
    guardar_json_atomico(output/'render_manifest.json',{'format':format,'source_run':str(run.resolve()),'geometric_resampling':'once; black uncovered borders; no crop','registros':log})
    return {'rendered':sum(r['rendered'] for r in log),'skipped':sum(not r['rendered'] for r in log)}

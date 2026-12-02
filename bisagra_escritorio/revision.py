"""Auditable delivery decisions; estimated batches and source files remain immutable."""
from pathlib import Path
from datetime import datetime,timezone
import copy,json
import numpy as np
from bisagra.entrada_salida import guardar_json_atomico

ACTIONS={'approve':'Aprobado','manual':'Corrección manual','keep':'Conservar sin estabilizar','exclude':'Excluir de la entrega','pending':'Sin decisión manual'}

def ruta_analisis(job):
    p=Path(job);return p if (p/'run.json').exists() else p/'analysis'

def cargar_decisiones(job,spec,rows):
    p=ruta_analisis(job)/'review_decisions.json'
    if not p.exists():return {}
    datos=json.loads(p.read_text(encoding='utf-8'))
    if datos['run_hash']!=spec['run_hash']:raise ValueError('Las decisiones pertenecen a otro análisis.')
    fuentes={r['source']['name']:r['source'] for r in rows};decisions={}
    for d in datos['history']:
        if fuentes.get(d['frame'])!=d['source']:raise ValueError('El inventario de una decisión no coincide: '+d['frame'])
        if d['action'] not in ACTIONS or not d.get('reason','').strip():raise ValueError('Decisión de revisión inválida.')
        if d['action']=='pending':decisions.pop(d['frame'],None)
        else:decisions[d['frame']]=d
    return decisions

def validar_rigida(matrix):
    m=np.asarray(matrix,dtype=float)
    if m.shape!=(3,3) or not np.isfinite(m).all() or not np.allclose(m[2],[0,0,1]) or not np.allclose(m[:2,:2].T@m[:2,:2],np.eye(2),atol=1e-6) or np.linalg.det(m[:2,:2])<0:
        raise ValueError('La corrección manual debe ser rígida y finita, sin escala ni perspectiva.')
    return m.tolist()

def guardar_decision(job,row,action,reason,matrix=None):
    return guardar_decisiones(job,[row],action,reason,matrix)[0]


def guardar_decisiones(job,rows,action,reason,matrix=None):
    """Valida todo el conjunto antes de guardar sus decisiones en una escritura."""
    if not rows:raise ValueError('Selecciona al menos un fotograma.')
    if action not in ACTIONS or not reason.strip():raise ValueError('Selecciona una acción y escribe el motivo de la revisión.')
    if action=='manual' and len(rows)!=1:raise ValueError('El ajuste manual corresponde a un solo fotograma.')
    analisis=ruta_analisis(job);spec=json.loads((analisis/'run.json').read_text(encoding='utf-8'));entradas=[];bloques={}
    for row in rows:
        indice=(row['ordinal']-spec['selection']['start'])//spec['selection'].get('step',1)
        bloque=analisis/f'batch_{indice//32:06d}.json'
        if bloque not in bloques:bloques[bloque]=json.loads(bloque.read_text(encoding='utf-8')) if bloque.exists() else []
        guardado=next((r for r in bloques[bloque] if r['source']['name']==row['source']['name']),None)
        if guardado is None or guardado['source']!=row['source'] or guardado['ordinal']!=row['ordinal']:raise ValueError('El cuadro no coincide con las medidas guardadas.')
        correccion=matrix
        if action=='approve':
            if guardado.get('status')!='accepted' or guardado.get('matrix_source_to_reference_original') is None:
                raise ValueError('No hay una corrección válida para aprobar en todos los cuadros seleccionados. Ajusta esos cuadros individualmente.')
            correccion=guardado['matrix_source_to_reference_original']
        correccion=validar_rigida(correccion) if action in ('manual','approve') else None
        entradas.append({'frame':guardado['source']['name'],'source':guardado['source'],'ordinal':guardado['ordinal'],'action':action,
                         'reason':reason.strip(),'matrix':correccion,'utc':datetime.now(timezone.utc).isoformat()})
    ruta=analisis/'review_decisions.json';datos={'schema':1,'run_hash':spec['run_hash'],'history':[]}
    if ruta.exists():
        datos=json.loads(ruta.read_text(encoding='utf-8'))
        if datos['run_hash']!=spec['run_hash']:raise ValueError('Las decisiones pertenecen a otro análisis.')
    datos['history'].extend(entradas);guardar_json_atomico(ruta,datos)
    return entradas


def aplicar_decisiones(job,spec,rows):
    decisions=cargar_decisiones(job,spec,rows);resultado=[]
    if not decisions:return rows
    for row in rows:
        d=decisions.get(row['source']['name'])
        if not d:resultado.append(row);continue
        efectiva=copy.deepcopy(row);efectiva['review_decision']=d;efectiva['estimated_status']=row['status']
        if d['action'] in ('approve','manual'):
            efectiva['status']='accepted';efectiva['matrix_source_to_reference_original']=validar_rigida(d['matrix'])
            R=np.asarray(spec['calibration']['reference_meta']['analysis_to_original']);S=np.asarray(row['metadata']['analysis_to_original'])
            efectiva['matrix']=(np.linalg.inv(R)@np.asarray(d['matrix'])@S).tolist()
        elif d['action'] in ('keep','exclude'):
            efectiva['status']='review';efectiva['matrix']=None;efectiva['matrix_source_to_reference_original']=None
        resultado.append(efectiva)
    return resultado

def estado_revision(row):
    action=row.get('review_decision',{}).get('action')
    if action:return action
    if row.get('status')!='accepted':return 'review'
    if row.get('warnings'):return 'warning'
    return 'accepted'

def necesita_revision(row):return estado_revision(row) in ('review','warning')

def distintivo(row):
    """Text and color shared by the player and the per-frame review workspace."""
    return {
        'review':('PENDIENTE · SIN CORRECCIÓN VÁLIDA','#ef6d6d'),
        'warning':('AVISO · CORRECCIÓN DISPONIBLE','#efbf58'),
        'approve':('VALIDADO · ESTIMACIÓN APROBADA','#73b7f0'),
        'manual':('VALIDADO · CORRECCIÓN MANUAL','#73b7f0'),
        'keep':('RESUELTO · CONSERVAR SIN ESTABILIZAR','#da9855'),
        'exclude':('RESUELTO · EXCLUIDO DEL VÍDEO','#a787cc'),
        'accepted':('ACEPTADO AUTOMÁTICAMENTE · SIN AVISOS','#62cba4')
    }[estado_revision(row)]

def etiqueta_estado(row):
    return {**ACTIONS,'accepted':'Estabilización aceptada','review':'Sin corrección válida','warning':'Aviso por revisar'}[estado_revision(row)]

def filas_entrega(rows):
    return [r for r in rows if r.get('review_decision',{}).get('action')!='exclude']

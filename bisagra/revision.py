"""Explicit manual decisions live beside, never inside, estimated measurements."""
from pathlib import Path
from datetime import datetime,timezone
import json
import numpy as np
from .entrada_salida import guardar_json_atomico,destino_seguro
from .proceso import registros

def guardar_correccion(run,output,frame,matrix,reason):
    run=Path(run);spec=json.loads((run/'run.json').read_text(encoding='utf-8'));output=destino_seguro(output,spec['source_root'])
    if not reason.strip():raise ValueError('Indica un motivo para la revisión')
    M=np.asarray(matrix,dtype=float)
    if M.shape!=(3,3) or not np.all(np.isfinite(M)) or not np.allclose(M[2],[0,0,1]):raise ValueError('Matriz afín inválida')
    if not np.allclose(M[:2,:2].T@M[:2,:2],np.eye(2),atol=1e-6) or np.linalg.det(M[:2,:2])<0:raise ValueError('Las decisiones manuales de la versión 0.2 solo admiten traslación y rotación')
    registro=next((r for r in registros(run) if r['source']['name']==frame),None)
    if registro is None:raise ValueError('El fotograma no pertenece a este análisis')
    datos={'schema':1,'run_hash':spec['run_hash'],'decisions':[]}
    if output.exists():
        datos=json.loads(output.read_text(encoding='utf-8'))
        if datos['run_hash']!=spec['run_hash']:raise ValueError('Las correcciones pertenecen a otro análisis')
    datos['decisions'].append({'frame':frame,'source':registro['source'],'matrix':M.tolist(),'reason':reason,'utc':datetime.now(timezone.utc).isoformat()})
    guardar_json_atomico(output,datos)
    return {'frame':frame,'decision_count':len(datos['decisions'])}

def cargar_correcciones(path,spec):
    if path is None:return {}
    datos=json.loads(Path(path).read_text(encoding='utf-8'))
    if datos['run_hash']!=spec['run_hash']:raise ValueError('El análisis de las correcciones no coincide')
    decisions={}
    for d in datos['decisions']:
        M=np.asarray(d['matrix'],dtype=float)
        if M.shape!=(3,3) or not np.all(np.isfinite(M)) or not np.allclose(M[2],[0,0,1]) or not np.allclose(M[:2,:2].T@M[:2,:2],np.eye(2),atol=1e-6) or np.linalg.det(M[:2,:2])<0:raise ValueError('Transformación revisada inválida')
        if not d['reason'].strip():raise ValueError('Falta el motivo de revisión')
        decisions[d['frame']]=d
    return decisions

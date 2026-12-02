"""Persistencia del formato de proyecto .bisagra."""
from pathlib import Path
import json
from bisagra.entrada_salida import guardar_json_atomico,destino_seguro

ESQUEMA=1

def save(path,configuracion,job=None):
    path=Path(path).resolve();fuente=configuracion.get('source')
    if fuente:destino_seguro(path,fuente)
    if path.suffix.lower()!='.bisagra':raise ValueError('Usa la extensión .bisagra para el proyecto.')
    configuracion=dict(configuracion)
    if fuente:configuracion['source']=str(Path(fuente).resolve())
    if job:
        carpeta=Path(job);especificacion=carpeta/'run.json' if (carpeta/'run.json').exists() else carpeta/'analysis'/'run.json'
        if not especificacion.exists():job=None
        if especificacion.exists() and configuracion.get('source')!=str(Path(json.loads(especificacion.read_text(encoding='utf-8'))['source_root']).resolve()):
            raise ValueError('La fuente seleccionada difiere del análisis abierto. Crea otro proyecto o vuelve a la fuente de ese trabajo.')
    datos={'aplicacion':'bisagra','version':ESQUEMA,'configuracion':configuracion,'trabajo':str(Path(job).resolve()) if job else None}
    path.parent.mkdir(parents=True,exist_ok=True);guardar_json_atomico(path,datos);return str(path)

def load(path):
    path=Path(path).resolve()
    if path.suffix.lower()!='.bisagra':raise ValueError('Selecciona un proyecto .bisagra.')
    datos=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(datos,dict) or datos.get('aplicacion')!='bisagra' or type(datos.get('version')) is not int or datos['version']!=ESQUEMA:raise ValueError('Versión de proyecto bisagra no compatible.')
    if not isinstance(datos.get('configuracion'),dict):raise ValueError('Configuración de proyecto inválida.')
    if datos.get('trabajo') is not None and not isinstance(datos['trabajo'],str):raise ValueError('Ruta de análisis inválida.')
    datos['job']=datos.get('trabajo')
    return datos

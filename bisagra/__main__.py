import argparse,json
from pathlib import Path
from .perfiles import FORMATOS,PREDETERMINADOS,validate
from .entrada_salida import inventario,leer_analisis,guardar_json_atomico
from .proceso import calibrar,analizar
from .representacion import representacion
from .informe import informe
from .revision import guardar_correccion

class Analizador(argparse.ArgumentParser):
    def format_usage(self):return super().format_usage().replace('usage:','uso:')
    def format_help(self):return super().format_help().replace('usage:','uso:')
    def error(self,mensaje):
        for original,traduccion in [('the following arguments are required:','faltan los argumentos obligatorios:'),('unrecognized arguments:','argumentos desconocidos:'),('invalid choice:','opción inválida:'),('choose from','elige entre'),('expected one argument','se esperaba un argumento')]:mensaje=mensaje.replace(original,traduccion)
        super().error(mensaje)

def main():
    p=Analizador(description='bisagra · Estabilización de película y revisión de incertidumbre',add_help=False,usage='%(prog)s orden [opciones]')
    p.add_argument('-h','--ayuda',action='help',help='Mostrar la ayuda y salir')
    p._positionals.title='Órdenes';p._optionals.title='Opciones'
    suborden=p.add_subparsers(dest='orden',required=True)
    q=suborden.add_parser('perfil');q.add_argument('--formato',choices=FORMATOS,required=True);q.add_argument('--zona',action='append',required=True,help='Una zona por referencia: x0,y0,x1,y1 entre 0 y 1');q.add_argument('--salida',required=True);q.add_argument('--modelo',choices=['traslacion','rigido-automatico','fisico-automatico'],default='traslacion')
    q=suborden.add_parser('inspeccionar');q.add_argument('fuente');q.add_argument('--muestras',type=int,default=5)
    q=suborden.add_parser('calibrar');q.add_argument('--referencia',required=True);q.add_argument('--perfil',required=True);q.add_argument('--salida',required=True)
    q=suborden.add_parser('analizar');q.add_argument('fuente');q.add_argument('--calibracion',required=True);q.add_argument('--salida',required=True);q.add_argument('--inicio',type=int,default=0);q.add_argument('--cantidad',type=int);q.add_argument('--paso',type=int,default=1);q.add_argument('--reanudar',action='store_true')
    q=suborden.add_parser('generar');q.add_argument('analisis');q.add_argument('--salida',required=True);q.add_argument('--formato',choices=['previsualizacion','png16','tiff16'],required=True);q.add_argument('--limite',type=int)
    q.add_argument('--correcciones')
    q=suborden.add_parser('informe');q.add_argument('analisis');q.add_argument('--salida',required=True)
    q=suborden.add_parser('corregir');q.add_argument('analisis');q.add_argument('--fotograma',required=True);q.add_argument('--dx',type=float,required=True);q.add_argument('--dy',type=float,required=True);q.add_argument('--motivo',required=True);q.add_argument('--salida',required=True)
    q=suborden.add_parser('lote');q.add_argument('trabajos');q.add_argument('--reanudar',action='store_true')
    q=suborden.add_parser('segmentar');q.add_argument('analisis')
    for opciones in suborden.choices.values():
        opciones._positionals.title='Argumentos';opciones._optionals.title='Opciones'
        ayuda=opciones._actions[0];opciones._remove_action(ayuda);opciones._optionals._group_actions.remove(ayuda)
        for bandera in ayuda.option_strings:opciones._option_string_actions.pop(bandera,None)
        opciones.add_argument('-h','--ayuda',action='help',help='Mostrar la ayuda y salir')
    a=p.parse_args()
    if a.orden=='perfil':
        if Path(a.salida).exists():raise FileExistsError(a.salida)
        perfil={'schema':1,'film_format':a.formato,'film_identity':FORMATOS[a.formato],'physical':{'perforation_mm':None,'pitch_mm':None,'perforations_per_frame':None,'source':None},'anchors':[{'id':f'physical_{i+1}','kind':'perforation','roi':[float(v) for v in zona.split(',')]} for i,zona in enumerate(a.zona)],'settings':{**PREDETERMINADOS,'model':{'traslacion':'translation','rigido-automatico':'rigid-auto','fisico-automatico':'physical-auto'}[a.modelo]}}
        perfil['capture']={'film_axis':'y','pixels_per_mm':None,'dimension_tolerance_fraction':.15}
        guardar_json_atomico(a.salida,validate(perfil));print(a.salida)
    elif a.orden=='inspeccionar':
        import numpy as np
        files=inventario(a.fuente);elegido=np.unique(np.linspace(0,len(files)-1,min(a.muestras,len(files)),dtype=int))
        print(json.dumps({'count':len(files),'total_bytes':sum(f['size'] for f in files),'first':files[0]['name'],'last':files[-1]['name'],'samples':[{'file':files[i]['name'],'metadata':leer_analisis(Path(a.fuente)/files[i]['name'])[1]} for i in elegido]},indent=2))
    elif a.orden=='calibrar':
        resultado=calibrar(a.referencia,json.loads(Path(a.perfil).read_text(encoding='utf-8-sig')),a.salida);print(json.dumps({'anchors':len(resultado['anchors']),'output':a.salida}))
    elif a.orden=='analizar':analizar(a.fuente,a.calibracion,a.salida,a.inicio,a.cantidad,a.paso,a.reanudar)
    elif a.orden=='generar':print(json.dumps(representacion(a.analisis,a.salida,('preview' if a.formato=='previsualizacion' else a.formato),a.limite,a.correcciones)))
    elif a.orden=='informe':print(json.dumps(informe(a.analisis,a.salida)))
    elif a.orden=='corregir':print(json.dumps(guardar_correccion(a.analisis,a.salida,a.fotograma,[[1,0,a.dx],[0,1,a.dy],[0,0,1]],a.motivo)))
    elif a.orden=='segmentar':
        from .segmentacion import segmentar_analisis
        print(json.dumps(segmentar_analisis(a.analisis)))
    else:
        trabajos=json.loads(Path(a.trabajos).read_text(encoding='utf-8'))['jobs']
        for trabajo in trabajos:analizar(trabajo['source'],trabajo['calibration'],trabajo['output'],trabajo.get('start',0),trabajo.get('count'),trabajo.get('step',1),a.reanudar)

if __name__=='__main__':main()

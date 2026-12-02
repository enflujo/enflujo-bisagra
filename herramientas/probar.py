"""Pruebas sin pantalla y con preferencias aisladas del usuario."""
from pathlib import Path
import json
import os
import sys
import tempfile
import unittest


def main():
    raiz=Path(__file__).resolve().parents[1]
    os.chdir(raiz);os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
    sys.path.insert(0,str(raiz/'tests'))
    from PySide6.QtCore import QSettings
    from bisagra_escritorio import preferencias
    with tempfile.TemporaryDirectory() as temporal:
        preferencias.ajustes=lambda:QSettings(str(Path(temporal)/'preferencias.ini'),QSettings.IniFormat)
        cargador=unittest.defaultTestLoader
        suite=cargador.loadTestsFromNames(sys.argv[1:]) if len(sys.argv)>1 else cargador.discover(str(raiz/'tests'))
        resultado=unittest.TextTestRunner(verbosity=1).run(suite)
        informe={'ejecutadas':resultado.testsRun,'fallos':len(resultado.failures),'errores':len(resultado.errors),
                 'omitidas':len(resultado.skipped),'motivos_omision':[motivo for _,motivo in resultado.skipped],
                 'correctas':resultado.wasSuccessful(),'python':sys.version.split()[0],'plataforma':sys.platform}
        salida=raiz/'results'/'publicacion';salida.mkdir(parents=True,exist_ok=True)
        (salida/'pruebas.json').write_text(json.dumps(informe,ensure_ascii=False,indent=2),encoding='utf-8')
        return 0 if resultado.wasSuccessful() else 1


if __name__=='__main__':raise SystemExit(main())

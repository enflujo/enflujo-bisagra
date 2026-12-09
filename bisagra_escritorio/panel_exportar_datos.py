"""Entrega de estabilización independiente del encuadre y la cadencia del vídeo."""

import csv
import time
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from bisagra.entrada_salida import destino_seguro, guardar_json_atomico

from . import estabilizacion, exportacion
from .dialogo_exportar_video import Tarea
from .instalacion_fusion import (
    NOMBRE,
    carpetas_scripts,
    contenido_importador,
    detectar_carpeta,
    estado_importador,
    instalar_importador,
)


def escribir_datos(trabajo, destino, kind):
    """Exporta medidas revisadas a JSON o CSV conservando ordinales e identidad de fuentes."""
    analisis, especificacion, filas = exportacion.cargar_analisis(trabajo)
    salida = destino_seguro(destino, especificacion["source_root"])
    if salida.exists():
        raise FileExistsError("Elige un archivo nuevo.")
    muestras = [
        {
            "source_index": r["ordinal"],
            "source": r["source"],
            "status": r["status"],
            "review": r.get("review_decision"),
            "matrix_source_to_reference_original": r.get("matrix_source_to_reference_original"),
        }
        for r in filas
    ]
    if kind == "json":
        guardar_json_atomico(
            salida,
            {
                "schema": 1,
                "run_hash": especificacion["run_hash"],
                "source_root": especificacion["source_root"],
                "coordinate_system": "original pixel centers; x right, y down; source to reference",
                "reference_index": especificacion["execution"]["reference_index"],
                "time_basis": "source image index; independent of playback FPS",
                "frames": muestras,
            },
        )
    else:
        with salida.open("x", newline="", encoding="utf-8-sig") as f:
            escritor = csv.writer(f)
            escritor.writerow(
                [
                    "source_index",
                    "file",
                    "status",
                    "review_action",
                    *[f"m{y}{x}" for y in range(3) for x in range(3)],
                ]
            )
            for r in muestras:
                m = r["matrix_source_to_reference_original"]
                escritor.writerow(
                    [
                        r["source_index"],
                        r["source"]["name"],
                        r["status"],
                        (r["review"] or {}).get("action", ""),
                        *([v for fila in m for v in fila] if m else [""] * 9),
                    ]
                )
    return {"file": str(salida), "frames": len(filas)}


def escribir_lanzador(carpeta, loader):
    """Escribe el lanzador de importación Lua con la ruta del paquete de datos."""
    ruta = Path(carpeta) / NOMBRE
    ruta.write_text(contenido_importador(Path(loader).name if loader else ""), encoding="utf-8")
    return ruta


def pasos_importacion():
    """Devuelve las instrucciones vigentes para instalar y abrir el importador de Fusion."""
    return (
        "1. En Resolve, selecciona el clip de tus imágenes originales y abre la página Fusion.\n\n"
        "2. En el menú superior, abre Espacio de trabajo (Workspace) → Scripts → bisagra Importar.\n\n"
        "3. En la ventana que se abre, pulsa «Elegir…» y selecciona el archivo indicado arriba. "
        "Después pulsa «Importar / reanudar».\n\n"
        "4. Cuando aparezca «COMPLETO», conecta los nodos en este orden:\n"
        "MediaIn → nuevo nodo de estabilización → MediaOut.\n"
        "Reproduce el clip para comprobar la estabilización."
    )


def guia_importacion(especificacion, filas, script, kind, parcial=False):
    """Compone la guía de importación y las condiciones concretas del paquete generado."""
    return (
        f"Archivo para elegir en el importador: {script}\n\n"
        + pasos_importacion()
        + "\n\n"
        + requisitos_importacion(especificacion, filas, kind, parcial)
    )


def requisitos_importacion(especificacion, filas, kind, parcial=False):
    """Describe continuidad, correspondencia de cuadros y límites de la entrega para Fusion."""
    h, w = especificacion["calibration"]["reference_meta"]["original_shape"]
    return (
        f"Imágenes originales: {especificacion['source_root']}\n"
        f"Resolución: {w} × {h}. Un original por fotograma; conserva el inicio, "
        "sin recortar ni cambiar de velocidad ni interpolar cuadros.\n"
        f"Tramo exportado: índices {filas[0]['ordinal']} a {filas[-1]['ordinal']} "
        f"({filas[0]['source']['name']} → {filas[-1]['source']['name']}).\n"
        + (
            "El análisis es parcial: aplica el nodo solo a ese tramo; fuera de él se puede prolongar la primera o última corrección.\n"
            if parcial
            else ""
        )
        + (
            "PlanarTransform es experimental: comprueba el resultado antes de usarlo en una entrega.\n"
            if kind == "planar"
            else ""
        )
        + "Conserva juntos todos los archivos y subcarpetas del paquete. Si lo mueves, elige el archivo desde su nueva ubicación. "
        "Las imágenes originales se necesitan por separado; el paquete no las incluye. "
        "El giro, el recorte y la cadencia de Exportar video no se aplican a estos datos. "
        "El importador necesita una edición de Resolve compatible con scripts gráficos."
    )


class PanelExportarDatos(QWidget):
    """Prepara datos y paquetes de Fusion a partir de medidas y decisiones guardadas."""

    def __init__(self, trabajo, parent=None):
        super().__init__(parent)
        self.trabajo = trabajo
        self.tarea = None
        self.ultimo_resultado = None
        self.ajustes = QSettings("EnFlujo", "bisagra")
        estado = estabilizacion.abrir_estado(trabajo)
        self.estado_trabajo = estado
        exterior = QVBoxLayout(self)
        zona = QScrollArea()
        zona.setWidgetResizable(True)
        zona.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.zona = zona
        contenido = QWidget()
        disposicion = QVBoxLayout(contenido)
        zona.setWidget(contenido)

        def texto(contenido, layout=disposicion):
            etiqueta = QLabel(contenido)
            etiqueta.setWordWrap(True)
            etiqueta.setTextFormat(Qt.PlainText)
            etiqueta.setTextInteractionFlags(Qt.TextSelectableByMouse)
            layout.addWidget(etiqueta)
            return etiqueta

        titulo = texto("Exportar datos", exterior)
        titulo.setStyleSheet("font-size:24px;font-weight:600")
        texto(
            f"{len(estado['rows']):,} fotogramas medidos · {'Análisis completo' if estado.get('complete') else 'Análisis parcial'}. Guarda las correcciones para usarlas en Fusion.",
            exterior,
        )
        self.button = QPushButton("Exportar datos para Fusion…")
        self.button.setObjectName("primario")
        self.button.clicked.connect(self.entregar)
        exterior.addWidget(self.button)
        self.estado = texto("", exterior)
        self.progreso = QProgressBar()
        self.progreso.hide()
        exterior.addWidget(self.progreso)
        exterior.addWidget(zona, 1)
        texto("Destino de los datos")
        self.kind = QComboBox()
        self.kind.addItem("Fusion · PlanarTransform (experimental)", "planar")
        self.kind.addItem("Fusion · Transform", "transform")
        self.kind.addItem("Otros programas · JSON", "json")
        self.kind.addItem("Otros programas · CSV", "csv")
        disposicion.addWidget(self.kind)
        self.formato_ayuda = texto("")

        self.preparacion = QGroupBox("Importador de Fusion")
        disposicion.addWidget(self.preparacion)
        instalacion = QVBoxLayout(self.preparacion)
        texto(
            "Se instala una vez. Después aparecerá como «bisagra Importar» en el menú de scripts.",
            instalacion,
        )
        self.estado_instalacion = texto("", instalacion)
        self.install = QPushButton()
        self.install.clicked.connect(self.guardar_importador)
        instalacion.addWidget(self.install)
        self.opciones_importador = QPushButton("Ver carpeta y opciones")
        self.opciones_importador.setCheckable(True)
        instalacion.addWidget(self.opciones_importador)
        self.detalles_importador = QWidget()
        detalles = QVBoxLayout(self.detalles_importador)
        detalles.setContentsMargins(0, 0, 0, 0)
        instalacion.addWidget(self.detalles_importador)
        self.opciones_importador.toggled.connect(self.detalles_importador.setVisible)
        self.opciones_importador.toggled.connect(
            lambda abierto: self.opciones_importador.setText(
                "Ocultar carpeta y opciones" if abierto else "Ver carpeta y opciones"
            )
        )
        self.ruta_importador = QLineEdit()
        self.ruta_importador.setPlaceholderText("Carpeta Scripts/Comp")
        self.ruta_importador.setAccessibleName("Carpeta de scripts de Fusion")
        detalles.addWidget(self.ruta_importador)
        fila = QHBoxLayout()
        detalles.addLayout(fila)
        elegir = QPushButton("Elegir carpeta…")
        elegir.clicked.connect(self.elegir_carpeta)
        fila.addWidget(elegir)
        detectar = QPushButton("Detectar carpeta")
        detectar.clicked.connect(lambda: self.cargar_carpeta(True))
        fila.addWidget(detectar)
        comprobar = QPushButton("Comprobar estado")
        comprobar.clicked.connect(self.comprobar_importador)
        fila.addWidget(comprobar)
        texto(
            "Si no aparece en el menú de Fusion, reinicia Resolve. El importador necesita una edición compatible con scripts gráficos.",
            instalacion,
        )
        self.ruta_importador.editingFinished.connect(self.comprobar_importador)
        self.cargar_carpeta()

        self.entrega = QGroupBox("Opciones de exportación")
        disposicion.addWidget(self.entrega)
        opciones = QVBoxLayout(self.entrega)
        self.ayuda_paquete = texto(
            "Elige dónde guardar el paquete. Contiene las correcciones; las imágenes originales se cargan por separado en Fusion.",
            opciones,
        )
        self.politica_label = texto("Si hay fotogramas pendientes de revisión", opciones)
        self.politica = QComboBox()
        self.politica.addItem("Detener la exportación para revisarlos (recomendado)", "stop")
        self.politica.addItem("Exportar conservándolos sin estabilizar", "uncorrected")
        opciones.addWidget(self.politica)
        self.groups = QComboBox()
        for grupo in estabilizacion.agrupar_tramos(estado["raw_rows"]):
            self.groups.addItem(
                f"{grupo[0]['source']['name']} → {grupo[-1]['source']['name']} · {len(grupo):,} cuadros"
            )
        self.groups.setVisible(not estado.get("complete"))
        opciones.addWidget(self.groups)
        if not estado.get("complete"):
            texto(
                "Elige el tramo medido. Se exportará una copia de ese avance y podrás continuar el análisis. En Fusion aplica la corrección solo a ese tramo; fuera de él puede prolongarse la primera o última corrección.",
                opciones,
            )
        self.abrir_salida = QPushButton("Abrir carpeta del paquete")
        self.abrir_salida.clicked.connect(self.abrir_carpeta_salida)
        self.abrir_salida.hide()
        opciones.addWidget(self.abrir_salida)
        self.copiar_ruta = QPushButton("Copiar ruta del archivo para importar")
        self.copiar_ruta.clicked.connect(self.copiar_archivo)
        self.copiar_ruta.hide()
        opciones.addWidget(self.copiar_ruta)

        self.siguiente = QGroupBox("Cómo importar los datos en Fusion")
        disposicion.addWidget(self.siguiente)
        pasos = QVBoxLayout(self.siguiente)
        self.archivo_label = texto("Archivo que debes elegir en la ventana del importador:", pasos)
        self.archivo_importar = QLineEdit()
        self.archivo_importar.setReadOnly(True)
        self.archivo_importar.setAccessibleName("Archivo que debes elegir en Fusion")
        pasos.addWidget(self.archivo_importar)
        opciones.removeWidget(self.copiar_ruta)
        pasos.addWidget(self.copiar_ruta)
        self.archivo_label.hide()
        self.archivo_importar.hide()
        self.guia = texto(
            "Pulsa «Exportar datos para Fusion…» arriba y elige dónde guardarlos. "
            "Al terminar verás aquí el archivo que debes abrir y los pasos para usarlo en Fusion.",
            pasos,
        )
        self.datos_secuencia = texto("", pasos)
        self.datos_secuencia.hide()
        self.ver_detalles = QPushButton("Ver requisitos de la secuencia")
        self.ver_detalles.setCheckable(True)
        pasos.addWidget(self.ver_detalles)
        self.ver_detalles.hide()
        self.ver_detalles.toggled.connect(self.datos_secuencia.setVisible)
        self.guia_inicial = self.guia.text()
        self.kind.currentIndexChanged.connect(self.actualizar_formato)
        self.actualizar_formato()
        disposicion.addStretch()

    def cargar_carpeta(self, detectar=False):
        producto = "resolve"
        guardada = self.ajustes.value("fusion/carpeta/" + producto, "")
        ruta = (
            detectar_carpeta(carpetas_scripts(producto)) if detectar or not guardada else guardada
        )
        self.ruta_importador.setText(str(ruta) if ruta else "")
        self.comprobar_importador()
        self.opciones_importador.setChecked(self.install.isEnabled() or not ruta)
        self.detalles_importador.setVisible(self.opciones_importador.isChecked())

    def elegir_carpeta(self):
        carpeta = QFileDialog.getExistingDirectory(
            self, "Elegir Scripts/Comp de Fusion", self.ruta_importador.text()
        )
        if carpeta:
            self.ruta_importador.setText(carpeta)
            self.comprobar_importador()

    def comprobar_importador(self):
        valor = self.ruta_importador.text().strip()
        self.install.setEnabled(False)
        if not valor:
            self.estado_instalacion.setText(
                "No se encontró una ruta. Elige la carpeta Comp dentro de Scripts de tu instalación."
            )
            self.install.setText("Instalar importador")
            return
        ruta = Path(valor).expanduser()
        if ruta.name.lower() != "comp" or ruta.parent.name.lower() != "scripts":
            self.estado_instalacion.setText(
                "La ruta debe terminar en Scripts/Comp. Elige esa carpeta."
            )
            self.install.setText("Instalar importador")
            return
        self.ajustes.setValue("fusion/carpeta/resolve", str(ruta))
        try:
            estado = estado_importador(ruta)
        except (OSError, UnicodeError) as e:
            self.estado_instalacion.setText("No se pudo comprobar esta carpeta: " + str(e))
            return
        etiquetas = {
            "actual": ("Importador instalado y al día en esta carpeta.", "Importador al día"),
            "anterior": (
                "Hay una versión diferente del importador. Actualízala; se conservará una copia de la anterior.",
                "Actualizar importador",
            ),
            "distinto": (
                "Hay un archivo con el mismo nombre y contenido diferente. Al reemplazarlo se guardará una copia.",
                "Reemplazar y guardar copia",
            ),
            "ausente": (
                "Importador sin instalar en esta carpeta."
                if ruta.parent.parent.is_dir()
                else "Ruta sugerida; no se encontró la carpeta de Fusion. Confirma la ruta o elige otra antes de instalar.",
                "Instalar importador",
            ),
        }
        mensaje, accion = etiquetas[estado]
        self.estado_instalacion.setText(mensaje)
        self.install.setText(accion)
        self.install.setEnabled(estado != "actual")

    def guardar_importador(self):
        try:
            ruta, copia = instalar_importador(self.ruta_importador.text().strip())
            self.comprobar_importador()
            self.opciones_importador.setChecked(False)
            self.estado_instalacion.setText(
                "Importador instalado y al día. Abre el menú Scripts de Fusion."
                + (f" Copia anterior: {copia}" if copia else "")
            )
        except (OSError, ValueError, UnicodeError) as e:
            self.estado_instalacion.setText(
                "No se pudo instalar: "
                + str(e)
                + " Elige otra carpeta de scripts con permiso de escritura."
            )

    def actualizar_formato(self):
        kind = self.kind.currentData()
        fusion = kind in ("planar", "transform")
        self.preparacion.setVisible(fusion)
        self.siguiente.setVisible(fusion)
        self.politica.setVisible(fusion)
        self.politica_label.setVisible(fusion)
        self.entrega.setTitle("Opciones de exportación" if fusion else "Guardar datos")
        self.ayuda_paquete.setVisible(fusion)
        self.formato_ayuda.setText(
            {
                "planar": "PlanarTransform guarda la corrección en un nodo planar. Es experimental: comprueba el resultado en Fusion antes de usarlo en tu entrega.",
                "transform": "Transform aplica desplazamiento y giro. Puedes usarlo como alternativa al nodo planar.",
                "json": "Guarda las matrices y la identidad de cada imagen para otros programas. No se importa con el asistente de Fusion.",
                "csv": "Guarda una tabla de matrices por fotograma. No se importa con el asistente de Fusion.",
            }[kind]
        )
        self.button.setText(
            "Exportar datos para Fusion…" if fusion else "Exportar datos · " + kind.upper() + "…"
        )
        self.ultimo_resultado = None
        self.estado.clear()
        self.abrir_salida.hide()
        self.copiar_ruta.hide()
        self.archivo_label.hide()
        self.archivo_importar.hide()
        self.archivo_importar.clear()
        self.ver_detalles.setChecked(False)
        self.ver_detalles.hide()
        self.datos_secuencia.hide()
        self.guia.setText(self.guia_inicial)

    def abrir_carpeta_salida(self):
        if self.ultimo_resultado:
            if not QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(Path(self.ultimo_resultado["file"]).parent))
            ):
                self.estado.setText(
                    "No se pudo abrir la carpeta. Ruta: "
                    + str(Path(self.ultimo_resultado["file"]).parent)
                )

    def copiar_archivo(self):
        from PySide6.QtWidgets import QApplication

        if self.ultimo_resultado and self.ultimo_resultado.get("script"):
            QApplication.clipboard().setText(self.ultimo_resultado["script"])

    def exportacion_lista(self, resultado):
        self.ultimo_resultado = resultado
        self.abrir_salida.show()
        self.estado.setText(
            f"{resultado['frames']:,} fotogramas exportados. "
            + (
                "Paquete listo para importar."
                if resultado.get("script")
                else "Archivo guardado: " + resultado["file"]
            )
        )
        self.abrir_salida.setText(
            "Abrir carpeta del paquete" if resultado.get("script") else "Abrir carpeta del archivo"
        )
        if resultado.get("script"):
            self.archivo_label.show()
            self.archivo_importar.setText(resultado["script"])
            self.archivo_importar.setCursorPosition(0)
            self.archivo_importar.show()
            self.guia.setText(pasos_importacion())
            self.copiar_ruta.show()
            self.datos_secuencia.setText(resultado["details"])
            self.ver_detalles.show()
            QTimer.singleShot(0, lambda: self.zona.ensureWidgetVisible(self.siguiente))
        else:
            self.copiar_ruta.hide()
            self.guia.setText(self.guia_inicial)

    def exportacion_fallida(self, mensaje):
        self.estado.setText("No se pudo exportar: " + mensaje)
        self.guia.setText(
            "La exportación no se completó. Resuelve el problema indicado arriba y vuelve a exportar."
        )

    def entregar(self):
        """Genera la entrega solicitada y congela antes un avance parcial cuando sea necesario."""
        kind = self.kind.currentData()
        politica = self.politica.currentData()
        trabajo = self.trabajo
        if kind in ("json", "csv"):
            ruta, _ = QFileDialog.getSaveFileName(
                self,
                "Exportar datos",
                str(Path(trabajo) / ("estabilizacion." + kind)),
                f"Datos de estabilización (*.{kind})",
            )
            if not ruta:
                return

            def fn(progreso, control):
                return escribir_datos(trabajo, ruta, kind)
        else:
            parent = QFileDialog.getExistingDirectory(self, "Dónde guardar el paquete para Fusion")
            if not parent:
                return
            carpeta = Path(parent) / (
                "bisagra-" + time.strftime("%Y%m%d-%H%M%S") + "-" + str(time.time_ns() % 1000000)
            )

            def fn(informar_progreso, cancelacion):
                if kind == "planar":
                    from .puente_planar import escribir_completo

                    resultado = escribir_completo(
                        trabajo, carpeta, politica, fps=str(self.estado_trabajo["fps"])
                    )
                else:
                    from .puente_resolve import escribir_completo

                    carpeta.mkdir()
                    resultado = escribir_completo(
                        trabajo,
                        carpeta / "cargar_transform.lua",
                        fps=str(self.estado_trabajo["fps"]),
                        rejected=politica,
                        progreso=informar_progreso,
                        control=cancelacion,
                    )
                lanzador = escribir_lanzador(carpeta, resultado["script"])
                _, especificacion, filas = exportacion.cargar_analisis(trabajo)
                guia = guia_importacion(
                    especificacion,
                    filas,
                    resultado["script"],
                    kind,
                    not self.estado_trabajo.get("complete"),
                )
                (carpeta / "LEEME - Importar en Fusion.txt").write_text(guia, encoding="utf-8")
                return {
                    "file": str(lanzador),
                    "script": resultado["script"],
                    "guide": guia,
                    "details": requisitos_importacion(
                        especificacion, filas, kind, not self.estado_trabajo.get("complete")
                    ),
                    "frames": resultado["frames"],
                }

        if not self.estado_trabajo.get("complete"):
            accion = fn
            grupo_indice = self.groups.currentIndex()
            copia = Path(self.trabajo) / ("avance-exportacion-" + str(time.time_ns()))

            def frozen(informar_progreso, cancelacion):
                nonlocal trabajo
                trabajo = estabilizacion.congelar_avance(self.trabajo, copia, grupo_indice)
                return accion(informar_progreso, cancelacion)

            fn = frozen
        self.button.setEnabled(False)
        self.kind.setEnabled(False)
        self.politica.setEnabled(False)
        self.groups.setEnabled(False)
        self.ultimo_resultado = None
        self.abrir_salida.hide()
        self.copiar_ruta.hide()
        self.archivo_label.hide()
        self.archivo_importar.hide()
        self.archivo_importar.clear()
        self.ver_detalles.setChecked(False)
        self.ver_detalles.hide()
        self.datos_secuencia.hide()
        if kind in ("planar", "transform"):
            self.guia.setText(
                "Preparando el paquete. Al terminar verás aquí el archivo que debes elegir y los pasos para importarlo."
            )
        self.progreso.setRange(0, 0)
        self.progreso.show()
        self.estado.setText("Preparando la exportación…")
        self.tarea = Tarea(fn)
        self.tarea.terminada.connect(self.exportacion_lista)
        self.tarea.fallida.connect(self.exportacion_fallida)
        self.tarea.progreso.connect(
            lambda n, t: (self.progreso.setValue(n), self.estado.setText(t))
        )
        self.tarea.finished.connect(self.terminar_tarea)
        self.tarea.start()

    def terminar_tarea(self):
        """Restaura los controles cuando Qt confirma la terminación del trabajador."""
        self.button.setEnabled(True)
        self.kind.setEnabled(True)
        self.politica.setEnabled(True)
        self.groups.setEnabled(True)
        self.progreso.hide()

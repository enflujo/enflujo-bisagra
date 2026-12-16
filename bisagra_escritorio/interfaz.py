"""Identidad de EnFlujo y organización de las etapas de estabilización."""

from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QStandardPaths, Qt, QTranslator
from PySide6.QtGui import QFont, QFontDatabase, QIcon
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from bisagra import __version__

from .controles import Detalles
from .fuente import VisorFuente
from .linea_tiempo import COLORES

RECURSOS = Path(__file__).parent / "recursos"


def crear_leyenda_tiempo():
    """Construye la leyenda usando los mismos colores y estados que la línea de tiempo."""
    leyenda = QWidget()
    leyenda.setObjectName("leyenda_tiempo")
    fila = QHBoxLayout(leyenda)
    fila.setContentsMargins(0, 0, 0, 0)
    fila.setSpacing(10)
    for estado, texto in [
        ("unmeasured", "Sin medir"),
        ("accepted", "Resuelto"),
        ("warning", "Aviso"),
        ("review", "Sin corrección"),
        ("exclude", "Excluido"),
    ]:
        grupo = QWidget()
        contenido = QHBoxLayout(grupo)
        contenido.setContentsMargins(0, 0, 0, 0)
        contenido.setSpacing(4)
        muestra = QWidget()
        muestra.setFixedSize(14, 9)
        muestra.setStyleSheet(
            f"background-color:{COLORES[estado]};"
            + (
                "border-top:3px solid #8b2424;"
                if estado == "review"
                else "border-top:3px solid #785300;"
                if estado == "warning"
                else "border:2px dashed #433052;"
                if estado == "exclude"
                else ""
            )
        )
        muestra.setToolTip(texto)
        etiqueta = QLabel(texto)
        etiqueta.setWordWrap(True)
        etiqueta.setMinimumWidth(0)
        contenido.addWidget(muestra)
        contenido.addWidget(etiqueta)
        fila.addWidget(grupo)
    fila.addStretch()
    return leyenda


class DeslizadorFotogramas(QSlider):
    """Un clic busca directamente el cuadro situado bajo el puntero."""

    def mousePressEvent(self, evento):
        if evento.button() == Qt.LeftButton:
            from PySide6.QtWidgets import QStyle, QStyleOptionSlider

            opcion = QStyleOptionSlider()
            self.initStyleOption(opcion)
            asa = self.style().subControlRect(
                QStyle.CC_Slider, opcion, QStyle.SC_SliderHandle, self
            )
            if not asa.contains(evento.position().toPoint()):
                surco = self.style().subControlRect(
                    QStyle.CC_Slider, opcion, QStyle.SC_SliderGroove, self
                )
                valor = QStyle.sliderValueFromPosition(
                    self.minimum(),
                    self.maximum(),
                    round(evento.position().x() - surco.x() - asa.width() / 2),
                    max(1, surco.width() - asa.width()),
                    opcion.upsideDown,
                )
                self.setSliderDown(True)
                self.setValue(valor)
                self.sliderMoved.emit(valor)
                evento.accept()
                return
        super().mousePressEvent(evento)


def aplicar_estilo(aplicacion):
    # La inicialización pertenece a QApplication, no a cada ventana o prueba.
    # Mantener el traductor instalado evita destruir/recrear objetos Qt activos.
    """Carga recursos y estilo de bisagra manteniendo un único traductor de Qt por aplicación."""
    if getattr(aplicacion, "_estilo_bisagra_aplicado", False):
        return
    aplicacion.setApplicationName("bisagra")
    aplicacion.setApplicationVersion(__version__)
    aplicacion.setOrganizationName("EnFlujo")
    aplicacion.traduccion_qt = QTranslator(aplicacion)
    if aplicacion.traduccion_qt.load("qtbase_es", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        aplicacion.installTranslator(aplicacion.traduccion_qt)
    aplicacion.setWindowIcon(QIcon(str(RECURSOS / "enflujo.svg")))
    aplicacion.setStyle("Fusion")
    if "Segoe UI" not in QFontDatabase.families():
        for carpeta in QStandardPaths.standardLocations(QStandardPaths.FontsLocation):
            for nombre in ("segoeui.ttf", "segoeuib.ttf"):
                fuente = Path(carpeta) / nombre
                if fuente.is_file():
                    QFontDatabase.addApplicationFont(str(fuente))
    familia = (
        "Segoe UI"
        if "Segoe UI" in QFontDatabase.families()
        else QFontDatabase.systemFont(QFontDatabase.GeneralFont).family()
    )
    aplicacion.setFont(QFont(familia, 10))
    aplicacion.setStyleSheet(
        """
        QWidget {background:#faf9f4;color:#242322;font:13px "Segoe UI";}
        QMainWindow {background:#faf9f4;}
        QLabel {padding:2px;}
        QLabel#titulo {font:700 22px "Segoe UI";}
        QLabel#etapa {font:700 16px "Segoe UI";padding:8px 2px;}
        QLabel#marca {font:600 22px "Segoe UI";}
        QLineEdit,QSpinBox,QDoubleSpinBox,QComboBox {background:#fffefa;border:1px solid #88847b;padding:6px 10px;min-height:20px;max-height:20px;selection-background-color:#4a46ce;selection-color:white;}
        QTableWidget {background:#fffefa;border:1px solid #88847b;selection-background-color:#4a46ce;selection-color:white;}
        QPushButton {background:transparent;border:1px solid #88847b;padding:6px 10px;min-height:20px;max-height:20px;text-align:left;}
        QPushButton:enabled:hover {background:#e7e5ff;border-color:#4a46ce;}
        QPushButton:enabled:pressed {background:#cfcbf4;border-color:#302d83;}
        QPushButton:disabled {background:#eeede5;color:#8d8980;border-color:#d6d3ca;}
        QPushButton#primary:enabled,QPushButton#primario:enabled,QPushButton[principal="true"]:enabled {background:#4a46ce;border-color:#4a46ce;color:white;}
        QPushButton#primary:enabled:hover,QPushButton#primario:enabled:hover,QPushButton[principal="true"]:enabled:hover {background:#38349f;border-color:#38349f;}
        QPushButton#primary:enabled:pressed,QPushButton#primario:enabled:pressed,QPushButton[principal="true"]:enabled:pressed {background:#292674;border-color:#292674;}
        QPushButton#primario[secundario="true"]:enabled {background:transparent;border-color:#88847b;color:#242322;}
        QPushButton#primario[secundario="true"]:enabled:hover {background:#e7e5ff;border-color:#4a46ce;}
        QPushButton#primario[secundario="true"]:enabled:pressed {background:#cfcbf4;border-color:#302d83;}
        QPushButton#navegacion {border:0;border-bottom:3px solid transparent;}
        QPushButton#navegacion:checked {background:#e7e5ff;border-bottom:3px solid #4a46ce;color:#302d83;font-weight:600;}
        QPushButton[transporte="true"] {text-align:center;}
        QPushButton[activo="true"] {background:#e7e5ff;border:1px solid #4a46ce;}
        QPushButton:focus {border:2px dashed #242322;padding:5px 9px;}
        QPushButton#navegacion:focus {border:2px dashed #242322;}
        QPushButton#navegacion:checked:focus {border-bottom:3px solid #4a46ce;}
        QLineEdit:focus,QSpinBox:focus,QDoubleSpinBox:focus,QComboBox:focus,QSlider:focus,QTabBar::tab:focus {border:2px solid #242322;}
        QLineEdit:disabled,QSpinBox:disabled,QDoubleSpinBox:disabled,QComboBox:disabled {background:#eeede5;color:#79756c;border-color:#d6d3ca;}
        QLabel[tono="aviso"] {background:#fff0c2;color:#674700;padding:6px;}
        QLabel[tono="listo"] {background:#e2eee7;color:#20533c;padding:6px;}
        QLabel[tono="neutro"] {color:#55524c;padding:6px;}
        QHeaderView::section {background:#eeede5;color:#242322;border:0;border-bottom:1px solid #cbc9c2;padding:5px;}
        QTabWidget::pane {border:0;border-top:1px solid #cbc9c2;}
        QTabBar::tab {padding:9px 12px;border-bottom:2px solid transparent;}
        QTabBar::tab:selected {color:#4a46ce;border-bottom:2px solid #4a46ce;}
        QScrollArea,QGraphicsView {border:0;}
        QSplitter::handle {background:#cbc9c2;width:1px;}
        QProgressBar {border:1px solid #cbc9c2;max-height:16px;text-align:center;}
        QProgressBar::chunk {background:#5757f7;}
        QMenuBar,QMenu {background:#faf9f4;}
        QMenu::item:selected {background:#e7e5ff;}
        QCheckBox::indicator {width:16px;height:16px;}
        QSlider::groove:horizontal {height:4px;background:#cbc9c2;}
        QSlider::handle:horizontal {width:12px;margin:-5px 0;background:#4a46ce;}
        QSlider:disabled::handle:horizontal {background:#8d8980;}
    """.replace("Segoe UI", familia)
    )
    aplicacion._estilo_bisagra_aplicado = True


def organizar(
    ventana,
    formulario,
    desplazamiento,
    divisor,
    derecha,
    vistas,
    titulo,
    pista,
    controles,
    acciones,
    leyenda,
):
    """Distribuye visores, controles y paneles de la ventana en las etapas de trabajo."""
    ventana.setWindowIcon(QIcon(str(RECURSOS / "enflujo.svg")))
    ventana.boton_analizar.setProperty("secundario", False)
    titulo.setText(f"bisagra · {__version__}")
    titulo.setObjectName("titulo")
    cabecera = QHBoxLayout()
    logo = QLabel()
    logo.setPixmap(QIcon(str(RECURSOS / "enflujo.svg")).pixmap(38, 38))
    marca = QLabel("EnFlujo")
    marca.setObjectName("marca")
    cabecera.addWidget(logo)
    cabecera.addWidget(marca)
    cabecera.addStretch()
    cabecera.addWidget(titulo)
    ventana.alternar_panel = QPushButton("Ocultar ajustes")
    ventana.alternar_panel.setCheckable(True)
    ventana.alternar_panel.setChecked(True)
    ventana.alternar_panel.setAccessibleName("Mostrar panel de ajustes")
    cabecera.addWidget(ventana.alternar_panel)

    def mostrar_panel(visible):
        desplazamiento.setVisible(visible)
        ventana.alternar_panel.setText("Ocultar ajustes" if visible else "Mostrar ajustes")

    ventana.alternar_panel.toggled.connect(mostrar_panel)

    proyecto = ventana.menuBar().addMenu("Proyecto")
    for etiqueta, metodo, atajo in [
        ("Nuevo", ventana.nuevo_proyecto, "Ctrl+N"),
        ("Abrir…", ventana.abrir_proyecto, "Ctrl+O"),
        ("Guardar", ventana.guardar_proyecto, "Ctrl+S"),
        ("Guardar como…", ventana.guardar_proyecto_como, "Ctrl+Shift+S"),
    ]:
        proyecto.addAction(etiqueta, metodo).setShortcut(atajo)
    ventana.menu_recientes = proyecto.addMenu("Abrir reciente")
    ventana.menu_recientes.aboutToShow.connect(ventana.actualizar_recientes)
    ventana.actualizar_recientes()
    proyecto.addAction("Reubicar originales…", ventana.reubicar_originales)
    ventana.accion_recuperar = proyecto.addAction(
        "Abrir análisis sin proyecto…", ventana.abrir_parcial
    )
    ventana.accion_recuperar.setToolTip(
        "Abre una carpeta de medidas cuando no tienes el archivo de proyecto. Después puedes guardar un proyecto que la enlace."
    )
    proyecto.addSeparator()
    ventana.accion_almacenamiento = proyecto.addAction(
        "Almacenamiento y caché…", ventana.abrir_almacenamiento
    )
    ventana.accion_herramientas_video = proyecto.addAction(
        "Preparar funciones de video…", ventana.configurar_herramientas_video
    )

    from .dialogo_actualizaciones import Actualizaciones

    ventana.actualizaciones = Actualizaciones(ventana)

    navegacion = QHBoxLayout()
    ventana.botones_vista = {}
    for clave, etiqueta, metodo in [
        ("fuente", "Fuente", ventana.ir_fuente),
        ("estabilizacion", "Estabilización", ventana.ir_estabilizacion),
        ("revision", "Revisión", lambda: ventana.revisar_fotograma(pending_first=True)),
        ("datos", "Exportar datos", ventana.exportar_datos),
        ("exportar_video", "Exportar video", ventana.ir_exportar_video),
    ]:
        boton = QPushButton(etiqueta)
        boton.setObjectName("navegacion")
        boton.setCheckable(True)
        boton.clicked.connect(lambda marcado=False, accion=metodo: accion())
        navegacion.addWidget(boton)
        ventana.botones_vista[clave] = boton
        if clave in ("revision", "datos", "exportar_video"):
            boton.setEnabled(False)
    cabecera_fija = QWidget()
    disposicion = QVBoxLayout(cabecera_fija)
    disposicion.addLayout(cabecera)
    disposicion.addLayout(navegacion)
    barra = ventana.addToolBar("Etapas")
    barra.setMovable(False)
    barra.addWidget(cabecera_fija)
    cabecera_fija.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    # Cada etapa tiene su propio desplazamiento vertical y un ancho adaptable.
    desplazamiento.setMinimumWidth(300)
    desplazamiento.setMaximumWidth(460)
    desplazamiento.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    ventana.elegir.setText("Elegir carpeta de originales…")
    ventana.cargar_secuencia.setText("Cargar / actualizar secuencia")
    ventana.detectar_referencias.setText("Detectar referencias")
    ventana.previous.setText("Anterior")
    ventana.next.setText("Siguiente")
    ventana.problema.setText("Siguiente pendiente")
    ventana.revisar_aqui.setText("Revisar cuadro")
    pista.hide()
    ventana.opciones_etapa = QStackedWidget()
    paginas = []
    pagina = QWidget()
    columna = QVBoxLayout(pagina)
    paginas.append(("Fuente", pagina))
    while formulario.count():
        elemento = formulario.takeAt(0)
        control = elemento.widget()
        if isinstance(control, QLabel) and control.text() == "ESTABILIZACIÓN":
            pagina = QWidget()
            columna = QVBoxLayout(pagina)
            paginas.append(("Estabilización", pagina))
        if control is not None:
            if isinstance(control, QLabel) and control.text() == "ESTABILIZACIÓN":
                control.hide()
                continue
            if isinstance(control, QLabel):
                control.setWordWrap(True)
                control.setMinimumHeight(max(control.minimumHeight(), control.heightForWidth(240)))
            control.setMinimumWidth(0)
            control.setSizePolicy(
                QSizePolicy.Ignored,
                QSizePolicy.Fixed
                if isinstance(control, (QPushButton, QLineEdit, QSpinBox, QComboBox))
                else QSizePolicy.Preferred,
            )
            columna.addWidget(control)
        elif elemento.spacerItem():
            columna.addStretch()
    for etiqueta, pagina in paginas:
        pagina.layout().setSpacing(5)
        zona = QScrollArea()
        zona.setWidgetResizable(True)
        zona.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        zona.setWidget(pagina)
        zona.setObjectName("opciones_fuente" if etiqueta == "Fuente" else "opciones_estabilizacion")
        ventana.opciones_etapa.addWidget(zona)
    ventana.recursos.setWordWrap(True)
    ventana.recursos.setMinimumWidth(0)
    ventana.recursos.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    paginas[-1][1].layout().insertWidget(0, ventana.recursos)
    ventana.recursos.hide()
    formulario.addWidget(ventana.opciones_etapa)
    divisor.setSizes([340, 1000])
    for control in [
        ventana.abrir,
        ventana.boton_exportar,
        ventana.exportar_analisis,
        ventana.observar,
        ventana.boton_revisar,
        ventana.comparacion_adicional,
    ]:
        control.hide()
    ventana.boton_exportar_avance.setText("Exportar video del tramo analizado…")
    ventana.boton_exportar_avance.setToolTip(
        "Exporta un tramo continuo ya medido aunque falten fotogramas por analizar. Si el análisis está en curso, primero guarda una pausa."
    )
    paginas[-1][1].layout().addWidget(ventana.boton_exportar_avance)
    tecnico = Detalles("Ajustes técnicos y experimentales")
    columna_estabilizacion = paginas[-1][1].layout()
    for indice in reversed(range(columna_estabilizacion.count())):
        control = columna_estabilizacion.itemAt(indice).widget()
        if (
            control is ventana.tareas_simultaneas
            or control is ventana.boton_adaptable
            or (isinstance(control, QLabel) and control.text() == "Tareas simultáneas")
        ):
            columna_estabilizacion.removeWidget(control)
            tecnico.columna.insertWidget(0, control)
    columna_estabilizacion.addWidget(tecnico)
    ventana.ajustes_tecnicos = tecnico
    ventana.fps.setSuffix(" fps")
    ventana.cadencias.setAccessibleName("Cadencia predefinida o personalizada")
    ventana.fps.setAccessibleName("Cadencia personalizada en fotogramas por segundo")
    etiqueta_fps = next(
        (w for w in paginas[-1][1].findChildren(QLabel) if w.text() == "Cadencia (fps)"), None
    )

    def mostrar_cadencia_personalizada(indice):
        ventana.fps.setVisible(indice == 5)
        if etiqueta_fps:
            etiqueta_fps.setVisible(indice == 5)

    ventana.cadencias.currentIndexChanged.connect(mostrar_cadencia_personalizada)
    mostrar_cadencia_personalizada(ventana.cadencias.currentIndex())
    for _, pagina in paginas:
        columna = pagina.layout()
        for indice in reversed(range(columna.count())):
            if columna.itemAt(indice).spacerItem():
                columna.takeAt(indice)
        columna.addStretch()
    ventana.cancelacion.setText("Cancelar operación")
    ventana.cancelacion.setToolTip(
        "Cancela la carga, detección o preparación en curso. Para la estabilización usa Pausar y guardar."
    )

    ventana.visores_etapa = QStackedWidget()
    pagina_fuente = QWidget()
    pagina_fuente.setObjectName("fuente")
    distribucion = QVBoxLayout(pagina_fuente)
    ventana.visor_fuente = VisorFuente()
    distribucion.addWidget(ventana.visor_fuente, 1)
    herramientas = QHBoxLayout()
    ajustar = QPushButton("Ajustar a la ventana")
    ajustar.clicked.connect(ventana.visor_fuente.ajustar)
    herramientas.addWidget(ajustar)
    ventana.boton_preparacion = QPushButton("Preparar imagen para el motor…")
    ventana.boton_preparacion.clicked.connect(ventana.preparar_imagen_motor)
    herramientas.addWidget(ventana.boton_preparacion)
    herramientas.addStretch()
    distribucion.addLayout(herramientas)
    ventana.visor_fuente.region_elegida.connect(ventana.agregar_region)
    ventana.visor_fuente.region_modificada.connect(ventana.ajustar_region)
    ventana.visor_fuente.referencia_borrada.connect(ventana.borrar_region)
    ventana.referencias.hide()
    pagina_estabilizacion = QWidget()
    pagina_estabilizacion.setObjectName("estabilizacion")
    distribucion_estabilizacion = QVBoxLayout(pagina_estabilizacion)
    # Trasladar el diseño completo mantiene el visor, el tiempo y los controles unidos.
    while vistas.count():
        estiramiento = vistas.stretch(0)
        elemento = vistas.takeAt(0)
        if elemento.widget():
            distribucion_estabilizacion.addWidget(elemento.widget(), estiramiento)
        elif elemento.layout():
            distribucion_estabilizacion.addLayout(elemento.layout())
    ventana.visores_etapa.addWidget(pagina_fuente)
    ventana.visores_etapa.addWidget(pagina_estabilizacion)
    vistas.addWidget(ventana.visores_etapa)
    ventana.visores_etapa.currentChanged.connect(lambda _: cambiar_vista(ventana))
    ventana.imagen_referencia = None
    controles.invalidate()
    distribucion_estabilizacion.invalidate()
    vistas.invalidate()
    marcar_vista(ventana)
    crear_barra_estabilizacion(ventana)


def crear_barra_estabilizacion(ventana):
    """Reúne acciones y progreso del análisis en una barra compartida por las vistas."""
    ventana.inicio.layout().removeWidget(ventana.progreso)
    ventana.barra_estabilizacion = QWidget()
    ventana.barra_estabilizacion.setObjectName("barra_estabilizacion")
    distribucion = QVBoxLayout(ventana.barra_estabilizacion)
    distribucion.setContentsMargins(12, 6, 12, 10)
    ventana.avance_fotogramas = QLabel("0 de 0 fotogramas procesados")
    distribucion.addWidget(ventana.avance_fotogramas)
    fila = QHBoxLayout()
    fila.setSpacing(8)
    distribucion.addLayout(fila)
    ventana.boton_pausa.setText("Pausar estabilización")
    ventana.boton_pausa.setToolTip("Pausar la estabilización y guardar el avance.")
    ventana.boton_reanudar.setText("Continuar estabilización")
    ventana.boton_reanudar.setToolTip("Continuar la estabilización guardada.")
    ventana.limpiar.setText("Limpiar estabilización")
    for boton in (ventana.boton_analizar, ventana.boton_pausa, ventana.boton_reanudar):
        boton.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        fila.addWidget(boton)
    fila.addWidget(ventana.progreso, 1)
    ventana.espacio_barra = QWidget()
    ventana.espacio_barra.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    fila.addWidget(ventana.espacio_barra, 1)
    ventana.espacio_barra.hide()
    fila.addSpacing(32)
    ventana.limpiar.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
    fila.addWidget(ventana.limpiar)
    ventana.takeCentralWidget()
    contenedor = QWidget()
    columna = QVBoxLayout(contenedor)
    columna.setContentsMargins(0, 0, 0, 0)
    columna.setSpacing(0)
    columna.addWidget(ventana.espacio_trabajo, 1)
    columna.addWidget(ventana.barra_estabilizacion)
    ventana.setCentralWidget(contenedor)


def cambiar_vista(ventana):
    """Selecciona una etapa y sincroniza sus visores, controles y navegación."""
    if ventana.visores_etapa.currentIndex() == 0:
        ventana.pausar_reproduccion()
    marcar_vista(ventana)


def marcar_vista(ventana):
    """Actualiza el estado visual de los botones según la etapa que permanece abierta."""
    pagina = ventana.espacio_trabajo.currentWidget()
    ventana.alternar_panel.setVisible(pagina is ventana.inicio)
    if hasattr(ventana, "barra_estabilizacion"):
        ventana.barra_estabilizacion.setVisible(pagina is ventana.inicio)
    if pagina is ventana.inicio:
        clave = "fuente" if ventana.visores_etapa.currentIndex() == 0 else "estabilizacion"
    elif hasattr(pagina, "etapa"):
        clave = pagina.etapa
    else:
        nombre = type(pagina).__name__
        clave = (
            "revision"
            if nombre in ("DialogoRevision", "DialogoRevision")
            else "datos"
            if nombre in ("PanelExportarDatos", "PanelExportarDatos")
            else "exportar_video"
        )
    for nombre, boton in ventana.botones_vista.items():
        boton.setChecked(nombre == clave)

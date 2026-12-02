# bisagra

El proyecto, los paquetes y los comandos se llaman **bisagra**. El motor está en `bisagra/`, la interfaz en `bisagra_escritorio/` y los proyectos usan únicamente `.bisagra`.

No añadas alias ni adaptadores para los nombres anteriores. Las preferencias y la carpeta de datos pertenecen a bisagra. El directorio compartido del espacio de trabajo conserva su ubicación para que otros agentes no pierdan su directorio actual.

Conserva los cambios de otros agentes: relee los archivos antes de editarlos y no restaures una copia anterior para resolver un conflicto.

Ejecuta las pruebas con `.venv/Scripts/python.exe -B -m herramientas.probar`. La entrada de escritorio es `bisagra_escritorio.aplicacion:main`; el lanzador local es `Abrir bisagra.vbs`.

# Publicar bisagra

## Regla rápida

- **Normal → Latest:** entrega recomendada para usuarios, también si es `0.x`.
- **Prueba → Pre-release:** pruebas anticipadas; no cambia Latest ni se ofrece como actualización automática.
- **Construcción → Artifacts:** paquetes para comprobar cambios sin crear una Release.

`0.x` indica desarrollo inicial, no obliga a usar Pre-release. Elige **patch** para corregir errores (0.1.1 → 0.1.2), **minor** para añadir funciones (0.1.1 → 0.2.0) y **major** para un cambio mayor de compatibilidad. Decide el paso a 1.0 cuando las funciones principales y el formato de proyecto estén suficientemente asentados.

El canal predeterminado es **prueba** mientras se recogen pruebas en equipos reales. Consulta [COMPATIBILIDAD.md](COMPATIBILIDAD.md) antes de recomendar un destino.

## Publicar una entrega

1. Sube los cambios a `main` y comprueba que **Actions → Pruebas** termine correctamente. Los pushes y las pull requests ejecutan pruebas; no publican.
2. Ejecuta **Actions → Construir descargables → Run workflow** sobre `main`, eligiendo un sistema o todos. Descarga los **Artifacts** de esa ejecución, extrae el ZIP de Actions y abre o instala el paquete incluido. Prueba abrir, analizar una secuencia, guardar/reabrir el proyecto y exportar. Comprueba las plataformas que vayas a anunciar; evita cambiar el código entre esta revisión y la publicación.
3. Abre **Actions → Publicar version → Run workflow**. Selecciona **main**, canal **normal** o **prueba** e incremento **patch** (predeterminado), **minor** o **major**. Pulsa **Run workflow**: esto autoriza la publicación al terminar las verificaciones.
4. Espera a que terminen las pruebas y los cinco destinos (Windows, Mac Apple Silicon e Intel, Linux x64 y ARM64). En **Releases**, comprueba las descargas y la marca **Latest** para una entrega normal o **Pre-release** para una prueba.
5. Antes de seguir trabajando, integra el commit del bot: `git pull --ff-only`.

El bot incrementa la versión, actualiza README y CHANGELOG, crea el commit y la etiqueta, construye desde esa misma revisión y comprueba paquetes y huellas SHA-256. Prepara un borrador, carga todas las descargas y solo entonces publica. No edites versiones ni etiquetas a mano. Los títulos de los commits forman las notas públicas: describe qué cambia para el usuario.

El incremento **auto** es opcional: interpreta `[patch]`, `[minor]`, `[major]` o `[skip release]` en el último commit; sin indicación usa patch. Para el uso habitual, elige directamente el incremento en el formulario.

## Mensajes de commits y notas de cambios

Las notas de cada versión reúnen los títulos de **todos los commits desde la etiqueta de versión anterior**, en orden cronológico. Puedes crear varios commits locales y subirlos juntos: cada título aporta una entrada a CHANGELOG y a la publicación en GitHub. El cuerpo del mensaje no se incluye en las notas automáticas.

Usa abreviaciones en español y describe el cambio que encontrará quien usa bisagra:

| Prefijo | Uso | Ejemplo de título |
|---|---|---|
| `noved.:` | Función nueva | `noved.: versión visible y actualizaciones dentro de bisagra` |
| `corr.:` | Corrección de un error | `corr.: conservar el encuadre al reabrir un proyecto` |
| `mej.:` | Mejora de una función | `mej.: exportar varios formatos en una sola operación` |
| `doc.:` | Documentación | `doc.: explicar cómo trasladar un proyecto a otro computador` |
| `mant.:` | Mantenimiento interno | `mant.: comprobar las descargas antes de publicarlas` |

Cada commit debe reunir un cambio coherente. Escribe un título que se entienda por sí solo; evita mensajes como «ajustes», «cambios varios» o «arreglar cosas». Usa el cuerpo para detalles adicionales y comprobaciones. Los prefijos describen el cambio; no deciden el incremento de versión. Los commits automáticos de publicación se omiten de las notas.

## Probar y después recomendar esa misma entrega

El canal **prueba** usa la misma numeración de tres números; se distingue por Pre-release y el título «prueba». Después de validarla, puedes promoverla sin reconstruir: **Releases → editar esa versión**, quita **Set as a pre-release**, marca **Set as the latest release**, quita «prueba» del título y ajusta las notas para describir la entrega normal. Guarda con **Update release**. Promueve únicamente la versión que quieres recomendar; conserva sus archivos y su etiqueta.

Estos mismos pasos permiten convertir **Bisagra 0.1.1 — experimental** en Latest, una vez comprobada. Cambiar los workflows no modifica publicaciones anteriores.

## Si algo falla

- **Falla una construcción o carga:** no se publica una Release incompleta. Usa **Re-run failed jobs** si basta con reintentar. Repetir la misma ejecución reutiliza su versión; una carga interrumpida deja un borrador recuperable.
- **Hay que corregir código:** haz commit y push; después inicia otra publicación manual. Puede quedar una etiqueta sin descarga: Releases muestra las entregas realmente publicadas.
- **El error ya está publicado:** corrígelo en una versión nueva. No reemplaces los archivos de una Release publicada.
- **main avanzó antes de preparar la versión:** la ejecución antigua se omite; revisa los cambios nuevos y vuelve a iniciar la publicación.

## Referencias

- Pruebas locales: `.venv/Scripts/python.exe -B -m herramientas.probar`.
- Paquetes y verificación: [Windows](PORTABLE_WINDOWS.md), [Mac](MACOS.md) y [FFmpeg](FFMPEG.md).
- Desarrollo y preparación de fuentes: [CONTRIBUTING.md](../CONTRIBUTING.md).

Los paquetes locales quedan en `dist/` y los informes en `results/publicacion/`; no se suben con el código. Los paquetes públicos deben excluir originales, videos de trabajo, proyectos personales, entornos y credenciales. La verificación automática no sustituye probar la aplicación descargada en otros computadores.

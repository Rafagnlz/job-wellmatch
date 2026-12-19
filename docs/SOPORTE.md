# Modo soporte: ver las corridas de quien instaló Job WellMatch

Para quien **instala el programa en el computador de otra persona** y quiere poder ayudarla: cada búsqueda, cada carta y cada error de esa instalación aparecen en **tu** panel de Opik, separados por persona. Es el lado del creador: la usuaria usa la app; tú la observas y le das soporte.

## Qué ves
- Un **proyecto de Opik por persona** (por ejemplo `wellmatch-ana`), con una traza por cada búsqueda o carta: los pasos del agente, cuánto tardó cada uno, las llamadas a Claude (modelo y tokens) y los errores.
- **Asume que también ves los textos**: lo que se le manda al modelo incluye el texto de su hoja de vida y de las ofertas, y lo que el modelo responde incluye sus cartas. Esto es la parte delicada (ver «Antes de activarlo»).
- Solo recibes datos mientras la app corre y hay internet. No ves su pantalla ni controlas su computador. Si Opik falla, la app sigue funcionando sin trazas.

## Antes de activarlo (consentimiento)
Son datos personales de otra persona. Úsalo **solo con su permiso, dicho claramente y antes de instalar**. Texto sugerido:

> «Voy a dejar activado un modo de soporte: yo podré ver tus búsquedas y lo que la app le envía a la inteligencia artificial, incluida tu hoja de vida y las cartas que prepare, solo para ayudarte si algo falla. La app te lo avisa en pantalla. Si quieres, lo apagas cuando quieras y yo dejo de ver todo.»

- La app **muestra un aviso permanente** en la parte de arriba mientras el modo soporte esté activo. No hay modo silencioso, a propósito.
- Para apagarlo, ella (o tú) pone `OPIK_ENABLED=false` en el archivo `.env` y reinicia la app. Luego, por tu lado, **borra el proyecto de esa persona en Opik** y **cambia (rota) la llave** si ya no la necesitas.
- No lo actives con datos de terceros que no sean de la propia usuaria.

## Cómo activarlo (una vez por persona)
1. **Un espacio de trabajo de Opik solo para soporte** (recomendado). La llave de Opik se guarda en texto plano en el `.env` de la otra persona, y esa llave abre **todo** el espacio de trabajo al que pertenece. Si es el mismo donde guardas tus propios experimentos y datasets, ella podría verlos y borrarlos. Revisa en Comet si tu plan permite crear un segundo espacio de trabajo; si no, usa esto **solo con personas de tu entera confianza**.
2. Crea una **llave de API** de ese espacio de trabajo (en Comet/Opik: *API keys*). Cópiala.
3. Instala en su PC con el comando de siempre y agrega el nombre del proyecto:
   ```
   powershell -ExecutionPolicy Bypass -File .\scripts\install_windows.ps1 -Schedule -SupportProject wellmatch-ana
   ```
   Eso deja `OPIK_PROJECT_NAME=wellmatch-ana` y `SUPPORT_MODE=true` en su `.env`.
4. Abre su `.env` (`notepad .env`) y pega **tú** `OPIK_API_KEY=` y `OPIK_WORKSPACE=` (el nombre del espacio de trabajo). El script nunca los pide ni los guarda: los pegas a mano.
5. Abre la app: arriba debe verse el aviso **«Modo soporte activo»**. Haz una búsqueda y entra a Opik: debe aparecer el proyecto `wellmatch-ana` con la traza.

Sin la llave en `.env`, el aviso no aparece y no se envía nada.

## Dónde ves cada cosa
- **Corridas de esa persona:** Opik → proyecto `wellmatch-<nombre>`.
- **Estado simple (sin Opik):** en su PC, la pestaña *Mis ofertas* muestra «Última búsqueda» y si falló.
- **Evaluación del programa (tuya, no depende de ninguna usuaria):** `uv run python scripts/run_local_eval.py --yes` (sin cuenta, con el CV ficticio); `uv run python scripts/run_language_matrix.py --yes --repeats 3` (el idioma no debe cambiar nada); `uv run python scripts/log_language_eval_to_opik.py --yes` (sube un experimento a Opik: el mismo CV en español e inglés, para comparar en *Experiments*); y los experimentos originales de `scripts/run_evals.py`, que piden etiquetas verificadas a mano en `data/labels/`.

## Lo que ya está verificado (19 dic 2026, contra Opik en la nube)
- Dos instalaciones simuladas (`wellmatch-demo-ana` con CV en español, `wellmatch-demo-beto` con CV en inglés) enviaron sus trazas a proyectos separados: la búsqueda, el puntaje de cada oferta y la preparación de la carta, con modelo, tokens y duración de cada paso.
- **Las trazas llevan el CV completo, con el nombre y el correo de la persona**, y las respuestas del modelo. Por eso el consentimiento no es un trámite.
- Sirve para dar soporte: en una de esas corridas la preparación de la carta tardó 182 s frente a 22 s en las otras, y la traza mostró que el tramo lento fue la llamada a Claude (174 s), no la comprobación de frases.
- La app ya **no escribe** `~/.opik.config` de nadie: la llave y el proyecto viajan solo en variables de entorno de ese proceso. (Antes, `opik.configure` sobrescribía ese archivo; con el modo soporte habría copiado tu llave al archivo personal de la otra persona.)

## Lo que todavía no está verificado
- Cuánto tiempo guarda Opik las trazas y si el plan gratis permite varios espacios de trabajo: revísalo en su documentación.
- Cómo se ve el panel en el navegador de otra persona: nunca debería poder abrirlo, pero su llave sí abre tu espacio de trabajo (ver arriba: usa uno aparte).

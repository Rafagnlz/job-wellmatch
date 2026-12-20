# Instalar Job WellMatch en Windows, paso a paso

Esta guía es para quien usa el computador de forma normal. No necesitas saber programar. La primera vez tarda **entre 15 y 30 minutos** (casi todo es esperar). Después, abrir la app toma menos de un minuto.

## Antes de empezar necesitas

| # | Qué | Para qué | Costo |
|---|---|---|---|
| 1 | Un computador con **Windows 10 u 11** e **internet** | Todo | — |
| 2 | **Una cuenta de Claude de pago que incluya Claude Code** | Es la «inteligencia» de Job WellMatch: lee tu hoja de vida, puntúa ofertas y escribe cartas. Usa tu propia cuenta, así que **no pagas una clave aparte**, pero sí gastas parte del uso de tu plan. | Es de pago. **Mira el precio y qué planes incluyen Claude Code en [claude.com/pricing](https://claude.com/pricing)** (cambia con el tiempo y no lo puedo prometer aquí). Sin plan de pago, la app abre pero no puede leer tu hoja de vida. |
| 3 | **Claude Code** instalado y con tu sesión iniciada (se explica abajo, Paso A) | Lo mismo: es el puente entre Job WellMatch y tu cuenta | Gratis (es un programa) |
| 4 | **Tu hoja de vida en PDF** | Sirve cualquier profesión: los cargos que busca salen de tu hoja de vida | — |
| 5 | *(Muy recomendado)* **Una llave de JSearch** | Sin ella solo verás ofertas de trabajo remoto de tecnología. Con ella, ofertas reales de tu país | Tiene un plan **gratis y limitado** (su archivo público de precios indica **50 solicitudes gratis incluidas**, sin aclarar si son por mes o una sola vez; confírmalo en [openwebninja.com](https://www.openwebninja.com/) al crear la cuenta. Cada búsqueda gasta **entre 1 y 3** (trae 10 ofertas por solicitud y puede repetirse hasta 2 veces si salen pocas buenas), así que con un cupo pequeño conviene buscar con medida). Necesitas crear una cuenta ahí y copiar tu «API key» |
| 6 | *(Opcional)* Conectar **Gmail** | Para que el correo de seguimiento te quede como borrador | Gratis, pero es técnico (ver «Conectar Gmail» al final) |

### Qué funciona sin ninguna llave y qué no

| | Sin llave de JSearch | Con llave de JSearch |
|---|---|---|
| Leer tu hoja de vida, puntuar, escribir carta y CV (PDF y Word), seguimiento | ✅ Funciona | ✅ |
| Ofertas **de tu país y tu profesión** | ❌ Casi nada: solo trabajos remotos de tecnología (Remotive) y una muestra de prueba | ✅ |

Lo que **siempre** necesita tu sesión de Claude (no es una llave, es tu cuenta): leer la hoja de vida, puntuar y escribir. Tampoco necesitas llave para Opik ni para Gmail; son extras.

### Palabras que vas a ver
- **PowerShell:** una ventana azul donde se escriben comandos. Tú solo vas a copiar y pegar.
- **Pegar en PowerShell:** copia el texto, haz **clic derecho** dentro de la ventana azul (o pulsa **Ctrl+V**) y luego pulsa **Enter**.
- **Ventana negra:** la que abre `Abrir Job WellMatch.bat`. Es el motor de la app: mientras esté abierta, la app funciona.

---

## Paso A. Instalar Claude Code e iniciar sesión (una sola vez)

1. Haz clic en el botón de Windows, escribe `powershell` y abre **Windows PowerShell** (ventana azul).
2. Pega esto y pulsa Enter:
   ```
   irm https://claude.ai/install.ps1 | iex
   ```
   *(Es el comando oficial. Si cambia, la guía vigente está en [code.claude.com/docs/en/getting-started/installation](https://code.claude.com/docs/en/getting-started/installation).)*
3. **Cierra** la ventana azul y ábrela otra vez. Escribe `claude` y pulsa Enter.
4. Escribe `/login` y pulsa Enter. Se abre el navegador: inicia sesión con tu cuenta de Claude.
5. ✅ **Debes ver:** de vuelta en la ventana azul, un mensaje de que la sesión quedó iniciada. Escribe `/exit` y Enter para salir.

Si ya tienes Claude Code con sesión iniciada, salta este paso.

## Paso B. Descargar Job WellMatch

1. En la página de GitHub de Job WellMatch haz clic en el botón verde **Code** y luego en **Download ZIP**.
2. Abre la carpeta **Descargas**, haz clic derecho en el archivo descargado → **Extraer todo...** → **Extraer**.
3. Mueve la carpeta extraída a **Documentos** (así no se pierde).
4. ✅ **Debes ver:** dentro de la carpeta, entre otros, `Abrir Job WellMatch.bat`, `INSTALAR.md` y una carpeta `scripts`.

## Paso C. Instalar (tarda entre 2 y 10 minutos)

1. Abre la carpeta de Job WellMatch. Haz clic en la **barra de direcciones** (arriba, donde dice la ruta), borra lo que haya, escribe `powershell` y pulsa Enter. Se abre una ventana azul **ya ubicada en esa carpeta**.
2. Pega esto y pulsa Enter:
   ```
   powershell -ExecutionPolicy Bypass -File .\scripts\install_windows.ps1 -Schedule
   ```
   - El `-ExecutionPolicy Bypass` evita el error «la ejecución de scripts está deshabilitada».
   - `-Schedule` además deja programada una búsqueda automática cada día a las **7:30 AM** (el computador debe estar encendido). Si no la quieres, quita ` -Schedule` del comando; la puedes borrar después con: `schtasks /Delete /TN "Job WellMatch - busqueda diaria" /F`
3. **No cierres la ventana.** Verás tres pasos:
   - «**Paso 1 de 3:** instalando Python y las piezas del programa». Pasa un buen rato sin escribir nada: es normal.
   - «**Paso 2 de 3:** comprobando Claude Code». Hace una pregunta mínima a tu Claude (gasta una cantidad muy pequeña de tu plan).
   - «**Paso 3 de 3:** listo el resto».
4. ✅ **Debes ver al final:** `Claude Code responde. La IA de Job WellMatch funcionara con tu cuenta.` y luego `Listo. Para usarlo: doble clic en 'Abrir Job WellMatch.bat'`.
5. ⚠️ Si en cambio ves **«FALTA Claude Code»** o **«no respondio»**: vuelve al Paso A (instalar o iniciar sesión) y ejecuta de nuevo el mismo comando del paso 2. Es seguro repetirlo.

## Paso D. (Muy recomendado) Poner la llave de JSearch

1. En la misma ventana azul escribe `notepad .env` y pulsa Enter. Se abre el Bloc de notas con la configuración.
2. Busca la línea `JSEARCH_API_KEY=` y pega tu llave **justo después del =**, sin espacios ni comillas. Ejemplo de forma: `JSEARCH_API_KEY=tu_llave_aqui`
3. **Archivo → Guardar** y cierra el Bloc de notas.
4. ✅ **Debes ver:** la línea con tu llave pegada. No toques las demás líneas.

## Paso E. Abrir la app

1. Haz **doble clic en `Abrir Job WellMatch.bat`**.
2. Si Windows muestra **«Windows protegió su PC»** (pasa con archivos descargados): pulsa **Más información** y luego **Ejecutar de todas formas**. El archivo es solo una lista de comandos que puedes leer con el Bloc de notas.
3. Se abre una **ventana negra** (déjala abierta) y a los pocos segundos tu navegador muestra Job WellMatch en una dirección como `http://127.0.0.1:7860`. La primera vez puede tardar hasta un minuto.
4. ✅ **Debes ver:** el título **Job WellMatch** con tres pestañas arriba (**Buscar**, **Mis ofertas**, **Seguimiento**) y un recuadro para subir tu hoja de vida.
5. Para apagar la app: **cierra la ventana negra**.

---

## Usarla

La app tiene tres pestañas:
- **🔎 Buscar:**
  1. Sube tu hoja de vida (PDF). Espera unos segundos: te muestra tu perfil.
  2. Marca dónde quieres trabajar (ciudades o remoto) y pulsa **Buscar ofertas**. Tarda alrededor de un minuto.
  3. Verás las ofertas ordenadas por qué tan bien encajan contigo (0 a 100), con lo que coincide y lo que te falta.
  4. Para la oferta que te interese, elígela en el menú y pulsa **Preparar carta y hoja de vida** (unos 30 segundos). La descargas en **PDF** (para enviar) o **Word** (por si quieres corregir algo). Si el agente no pudo comprobar una frase contra tu hoja de vida real, te la marca en naranja: revísala antes de enviar.
  5. **💾 Guardar en Mis ofertas** la guarda para después.
- **💼 Mis ofertas:** tus ofertas guardadas. **Listas para aplicar** ya tienen CV y carta (**Ver CV y carta** para revisarlos). **Aplicar ↗** abre la oferta y la registra como aplicada; **Descartar** la quita. **🔄 Buscar ofertas nuevas ahora** hace la búsqueda automática en el momento. Si subes otra hoja de vida, verás un aviso y el botón **Re-puntuar con mi hoja de vida actual**.
- **⏰ Seguimiento:** las postulaciones con **7 días** sin respuesta. **✉️ Crear borrador en Gmail** deja el correo listo en tus borradores (tú lo revisas y lo envías); sin Gmail conectado te muestra el texto para copiar. Cuando te contesten, cambia el estado (Entrevista, Oferta, Rechazada).

**Cada día:** si usaste `-Schedule`, a las 7:30 el agente busca, puntúa y prepara CV y carta de las mejores (máximo 3 al día). Lo ves en **Mis ofertas**.

**Plan B con otros cargos (opcional):** copia `data\focus.example.json` a `data\candidate\focus.json`, ábrelo con el Bloc de notas y escribe tus cargos, en español, como aparecen en los avisos de tu país.

## Si algo sale mal

| Qué ves | Qué hacer |
|---|---|
| «la ejecución de scripts está deshabilitada» | Usa el comando completo del Paso C (con `-ExecutionPolicy Bypass`). |
| «uv no se reconoce» o similar al instalar | Cierra la ventana azul, ábrela de nuevo desde la carpeta (Paso C.1) y repite el comando. |
| La instalación se queda parada varios minutos | Es normal hasta ~10 minutos. Si pasa de 15, ciérrala y repite el comando; sigue donde quedó. |
| La app abre pero no lee mi hoja de vida | Tu sesión de Claude no está iniciada o tu plan no incluye Claude Code. Repite el Paso A (`claude` → `/login`) y revisa tu plan. |
| Solo veo ofertas de tecnología | Falta la llave de JSearch (Paso D) o se acabó tu cupo del mes. |
| La ventana negra se cierra sola | Ejecuta de nuevo el instalador (Paso C) y mira el mensaje de error que deja. |
| La app abre en otro número (`7861`, `7862`...) | Normal si el 7860 está ocupado. Usa la dirección que dice la ventana negra. |
| «Buscar ofertas nuevas ahora» o la búsqueda diaria muestra un error en rojo | Léelo: dice el motivo. Nada falla en silencio. |

## Conectar Gmail (opcional; lo hace quien instala, una sola vez)
Es la parte más técnica. Si no la haces, Job WellMatch funciona igual y solo te muestra el texto del correo para copiar.
1. En [Google Cloud Console](https://console.cloud.google.com/) crea un proyecto y activa la **Gmail API**. En «Pantalla de consentimiento de OAuth» elige **Externo** y luego **Publicar app** («En producción»). Si la dejas «En pruebas», Google borra el permiso cada 7 días. Como es para uso personal, no hace falta la verificación de Google: al conectar verás «Google no verificó esta app» → **Configuración avanzada** → **Ir a …**.
2. En «Credenciales» crea un **ID de cliente de OAuth** de tipo **App de escritorio** y descarga el archivo JSON.
3. Guárdalo como `data\candidate\gmail\credentials.json` dentro de la carpeta del programa (crea las carpetas que falten).
4. La primera vez que pulses **✉️ Crear borrador en Gmail**, Google te pide permiso para «redactar correos». Acéptalo y queda conectado. La app **solo crea borradores; nunca envía**.

## Qué debes saber
- **Job WellMatch nunca envía nada por ti.** Tú revisas y aplicas.
- Revisa siempre el CV y la carta: el agente revisa cada frase contra tu hoja de vida real, pero tú firmas lo que envías.
- Tus datos (hoja de vida, ofertas, paquetes) se quedan en tu computador; solo el texto necesario viaja a Claude para que lo procese.
- **Modo soporte (solo si quien te instaló lo activó, y con tu permiso):** arriba de la app verás un aviso naranja que dice «Modo soporte activo». Significa que esa persona puede ver tus búsquedas y los textos que se envían al modelo (tu hoja de vida, las ofertas, las cartas) para ayudarte si algo falla. Si no ves ese aviso, nadie ve nada. Para apagarlo, pon `OPIK_ENABLED=false` en el archivo `.env` y reinicia la app.
- Esta forma de usar Claude es para **uso personal con tu propia cuenta**. No la compartas con otras personas a través de tu sesión.

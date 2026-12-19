<#
  Job WellMatch - instalador para Windows.
  Uso (PowerShell, dentro de la carpeta del proyecto):   .\scripts\install_windows.ps1 [-Schedule]
  -Schedule  deja programada la busqueda diaria (7:30 AM) con el Programador de tareas.
  -SupportProject <nombre>  modo soporte (para quien instala en el PC de otra persona): las corridas de esta
             instalacion se ven en el Opik de quien instala, en el proyecto <nombre>. Avisa en pantalla a la
             usuaria. Ver docs\SOPORTE.md. La llave de Opik NO la pide el script: se pega a mano en .env.
  La IA usa la sesion de Claude Code que ya tiene este computador (claude -p): no pide claves de pago.
  No pide ni guarda claves: la de JSearch (opcional) la pega quien instala en el archivo .env.
#>
param([switch]$Schedule, [string]$SupportProject = "")
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
  Write-Host "Instalando uv (gestor de Python oficial de Astral)..."
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  $env:Path = "$HOME\.local\bin;$env:Path"
}
Write-Host "Paso 1 de 3: instalando Python y las piezas del programa. Tarda entre 2 y 10 minutos; no cierres esta ventana."
uv sync --no-dev --quiet
if ($LASTEXITCODE -ne 0) { throw "No se pudieron instalar las piezas del programa. Revisa tu internet y vuelve a ejecutar este mismo comando." }
Write-Host "  Listo: piezas instaladas."

# .env: la IA va por la sesion de Claude Code (LLM_PROVIDER=claude_cli, ya es el valor de .env.example).
if (-not (Test-Path .env)) {
  Copy-Item .env.example .env
  Write-Host "Creado .env (la IA usa tu sesion de Claude Code; no hace falta clave de pago)."
  Write-Host "Opcional: pega la clave de JSearch junto a JSEARCH_API_KEY= para traer mas ofertas reales."
}

# Modo soporte (opcional): solo cambia el nombre del proyecto en Opik y enciende el aviso para la usuaria.
if ($SupportProject) {
  $utf8 = New-Object System.Text.UTF8Encoding $false
  $envText = [System.IO.File]::ReadAllText("$PWD\.env", $utf8)
  $envText = $envText -replace '(?m)^OPIK_PROJECT_NAME=.*$', "OPIK_PROJECT_NAME=$SupportProject"
  $envText = $envText -replace '(?m)^SUPPORT_MODE=.*$', 'SUPPORT_MODE=true'
  [System.IO.File]::WriteAllText("$PWD\.env", $envText, $utf8)
  Write-Host "Modo soporte activado para el proyecto '$SupportProject'."
  Write-Host "  Falta pegar OPIK_API_KEY y OPIK_WORKSPACE en .env (abrelo con:  notepad .env ). Sin eso no se envia nada."
  Write-Host "  Avisale a la persona, con sus palabras, que ahora puedes ver sus corridas (ver docs\SOPORTE.md)."
}

# Claude Code tiene que estar instalado y con la sesion iniciada una vez.
Write-Host "Paso 2 de 3: comprobando Claude Code..."
if (Get-Command claude -ErrorAction SilentlyContinue) {
  $claudeOk = $false
  # Windows PowerShell 5.1 trata como error cualquier aviso que claude escriba en stderr (por ejemplo
  # "tu sesion vence pronto") aunque la respuesta sea correcta: por eso se baja el modo estricto aqui
  # y se juzga solo por el codigo de salida y por la respuesta (stdout).
  $prevEap = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  try {
    $answer = (& claude -p "Responde solo la palabra: ok" 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -eq 0 -and $answer) { $claudeOk = $true }
  } catch { }
  $ErrorActionPreference = $prevEap
  if ($claudeOk) {
    Write-Host "  Listo: Claude Code responde. La IA de Job WellMatch funcionara con tu cuenta."
  } else {
    Write-Host "`n  ATENCION: Claude Code esta instalado pero no respondio (lo mas probable: falta iniciar sesion)."
    Write-Host "  Escribe  claude  y pulsa Enter; luego escribe  /login  y sigue los pasos en el navegador."
    Write-Host "  Cuando termines, cierra esa ventana. La app abre igual, pero no podra leer tu hoja de vida hasta que Claude responda.`n"
  }
} else {
  Write-Host "`n  FALTA Claude Code. Instalalo con este comando (pegalo en PowerShell):  irm https://claude.ai/install.ps1 | iex"
  Write-Host "  Guia oficial: https://code.claude.com/docs/en/getting-started/installation"
  Write-Host "  Luego escribe  claude  y pulsa Enter, escribe  /login  y vuelve a ejecutar este instalador."
  Write-Host "  Sin eso la app abre, pero no puede leer tu hoja de vida ni puntuar ofertas.`n"
}
Write-Host "Paso 3 de 3: listo el resto."

# Los cargos a buscar salen de la hoja de vida que subas. data\focus.example.json es solo un ejemplo
# opcional (si quieres un plan B con otros cargos, copialo a data\candidate\focus.json y editalo).

if ($Schedule) {
  $uv = (Get-Command uv).Source
  $cmd = "cmd /c cd /d `"$PWD`" && `"$uv`" run --no-dev python -m job_scout.tracker.daily"
  schtasks /Create /F /SC DAILY /ST 07:30 /TN "Job WellMatch - busqueda diaria" /TR $cmd | Out-Null
  Write-Host "Busqueda diaria programada a las 7:30 AM (el computador debe estar encendido)."
}
Write-Host "`nListo. Para usarlo: doble clic en 'Abrir Job WellMatch.bat' (en esta carpeta).`n  Ahi subes tu hoja de vida (pestana Buscar) y ves tus ofertas (Mis ofertas y Seguimiento)."

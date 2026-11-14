@echo off
setlocal
set CERT_DIR=%~dp0..\certs

where mkcert >nul 2>&1
if errorlevel 1 (
  echo mkcert is not installed. Install it first, e.g.:
  echo   winget install FiloSottile.mkcert
  echo or: choco install mkcert
  echo Then run this script again.
  exit /b 1
)

set "LAN_IP=%~1"
if not defined LAN_IP (
  for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4"') do (
    if not defined LAN_IP set "LAN_IP=%%a"
  )
)
if defined LAN_IP set "LAN_IP=%LAN_IP: =%"

if not exist "%CERT_DIR%" mkdir "%CERT_DIR%"
cd /d "%CERT_DIR%"

mkcert -install
if defined LAN_IP (
  echo Generating certificate for localhost, loopback, and LAN IP %LAN_IP%
  del /q localhost+*.pem 2>nul
  mkcert localhost 127.0.0.1 ::1 %LAN_IP%
) else (
  echo Could not detect a LAN IPv4 address; generating a localhost-only certificate.
  del /q localhost+*.pem 2>nul
  mkcert localhost 127.0.0.1 ::1
)

set "KEY_FILE="
for %%f in ("localhost+*-key.pem") do set "KEY_FILE=%%~nxf"
if not defined KEY_FILE (
  echo Expected a generated localhost+*-key.pem file but none was found.
  exit /b 1
)
set "CERT_FILE=%KEY_FILE:-key=%"

if exist "key.pem" del "key.pem"
if exist "cert.pem" del "cert.pem"
ren "%KEY_FILE%" key.pem
ren "%CERT_FILE%" cert.pem

echo.
echo Certificates written to:
echo   %CERT_DIR%\key.pem
echo   %CERT_DIR%\cert.pem
if defined LAN_IP echo Android URL: https://%LAN_IP%:5173
echo Restart "npm run dev" to serve over HTTPS.
endlocal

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

if not exist "%CERT_DIR%" mkdir "%CERT_DIR%"
cd /d "%CERT_DIR%"

mkcert -install
mkcert -client localhost 127.0.0.1 10.94.211.230 ::1

for %%f in (localhost+2-key.pem localhost+2.pem) do (
  if not exist "%%f" (
    echo Expected file %%f not found. Check the mkcert output above.
    exit /b 1
  )
)

if exist "key.pem" del "key.pem"
if exist "cert.pem" del "cert.pem"
ren "localhost+2-key.pem" key.pem
ren "localhost+2.pem" cert.pem

echo.
echo Certificates written to:
echo   %CERT_DIR%\key.pem
echo   %CERT_DIR%\cert.pem
echo Restart "npm run dev" to serve over HTTPS.
endlocal
@echo off
setlocal
cd /d "%~dp0"

echo RSS Companion - servidor local para teste
echo.

where py >nul 2>nul
if errorlevel 1 (
  echo ERRO: o Python 3 nao foi encontrado neste computador.
  echo Instale Python 3.11 ou mais recente, marque "Add python.exe to PATH" e tente de novo.
  echo Este arquivo inicia o servidor; ele nao instala Flutter nem compila o aplicativo.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Preparando o ambiente local. Isso acontece apenas na primeira vez.
  py -3 -m venv .venv
  if errorlevel 1 goto :failed
)

echo Instalando/verificando o Flask...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :failed

if not exist "data" mkdir data
set "RSS_BACKEND_DB=%CD%\data\companion.sqlite3"
set "RSS_PROFILE_DIR=%CD%\data\perfis"
set "FLASK_APP=app"

echo.
echo Servidor local: http://127.0.0.1:8001/
echo No app, use: http://127.0.0.1:8001/api/v1
echo Para parar, feche esta janela.
echo.
start "" http://127.0.0.1:8001/api/v1/health
".venv\Scripts\python.exe" -m flask --app app run --host 127.0.0.1 --port 8001
if errorlevel 1 goto :failed
exit /b 0

:failed
echo.
echo O servidor nao iniciou. Confira se o Python esta instalado e se a internet esta disponivel na primeira execucao.
pause
exit /b 1

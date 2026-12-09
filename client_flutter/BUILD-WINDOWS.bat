@echo off
setlocal
cd /d "%~dp0"

echo RSS Companion - build do app para Windows
echo.
where flutter >nul 2>nul
if errorlevel 1 (
  echo ERRO: Flutter nao foi encontrado no PATH.
  echo Instale o Flutter SDK e abra um novo terminal.
  pause
  exit /b 1
)

if not exist windows\CMakeLists.txt (
  echo Gerando arquivos nativos do Windows...
  flutter create --platforms=windows .
  if errorlevel 1 goto :fail
)

echo Baixando dependencias...
flutter pub get
if errorlevel 1 goto :fail

echo Compilando versao Release...
flutter build windows --release
if errorlevel 1 goto :fail

echo.
echo Build concluido. O executavel e dependencias estao em:
echo %CD%\build\windows\x64\runner\Release\
echo Copie a pasta Release inteira, nao apenas o .exe.
pause
exit /b 0

:fail
echo.
echo A compilacao falhou. Leia o erro acima e confira Flutter, Visual Studio e Windows SDK.
pause
exit /b 1

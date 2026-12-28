@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Montador de videos de ativacao

echo ============================================
echo   Montador de videos de ativacao
echo ============================================
echo.

where ffmpeg >nul 2>&1
if errorlevel 1 (
  echo [ERRO] O FFmpeg nao foi encontrado neste computador.
  echo.
  echo Instale o FFmpeg e depois abra este arquivo de novo.
  echo Passo a passo: veja o arquivo README.md
  echo.
  pause
  exit /b 1
)

where ffprobe >nul 2>&1
if errorlevel 1 (
  echo [ERRO] O ffprobe nao foi encontrado. Reinstale o FFmpeg completo.
  echo.
  pause
  exit /b 1
)

set "PY_CMD="
where py >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3"
if not defined PY_CMD (
  where python >nul 2>&1
  if not errorlevel 1 set "PY_CMD=python"
)
if not defined PY_CMD (
  echo [ERRO] O Python nao foi encontrado.
  echo Instale o Python 3.10 ou superior em https://www.python.org/downloads/
  echo Marque a opcao "Add python.exe to PATH" durante a instalacao.
  echo.
  pause
  exit /b 1
)

echo Verificando dependencias...
%PY_CMD% -m pip install -r requirements.txt
if errorlevel 1 (
  echo [ERRO] Nao foi possivel instalar as dependencias do Python.
  pause
  exit /b 1
)

if not exist "fundos" mkdir "fundos"
if not exist "saida" mkdir "saida"
if not exist "cache" mkdir "cache"

echo.
echo Abrindo o aplicativo no navegador...
echo Para encerrar, feche esta janela ou pressione Ctrl+C.
echo.
%PY_CMD% -m streamlit run app.py --browser.gatherUsageStats false
if errorlevel 1 pause

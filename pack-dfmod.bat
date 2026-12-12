@echo off
rem pack-dfmod.bat - build .dfmod files without Unity (Weeberfall-style mods: png / wav / json / xml / txt / cs).
rem   Drag a *.dfmod.json onto this file, or run:
rem     pack-dfmod.bat "D:\...\Assets\Game\Mods\WeeberfallBase\WeeberfallBase.dfmod.json"
rem     pack-dfmod.bat all          (every *.dfmod.json under MODS below)
rem   Output: <DFU project>\ModBuilds\StandaloneWindows\<mod title>.dfmod
setlocal
set "MODS=D:\Modding\DFU\mods\DFU Source Codes\daggerfall-unity-1.1.1-cve-2025\Assets\Game\Mods"
set "HERE=%~dp0"

where uv >nul 2>nul
if %errorlevel%==0 ( set "RUN=uv run --script" ) else ( set "RUN=py -3" )
if "%RUN%"=="py -3" ( py -3 -c "import UnityPy, numpy, PIL" 2>nul || py -3 -m pip install --user UnityPy numpy pillow )

if "%~1"=="" ( echo Drag a .dfmod.json onto this file, or pass "all". & pause & exit /b 1 )
if /I "%~1"=="all" (
  %RUN% "%HERE%dfmod_pack.py" --all "%MODS%" %2 %3 %4
) else (
  %RUN% "%HERE%dfmod_pack.py" "%~f1" %2 %3 %4
)
echo.
pause

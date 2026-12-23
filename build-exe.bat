@echo off
rem Builds DfmodPacker.exe (single file, no console) into .\dist using PyInstaller.
cd /d "%~dp0"
where uv >nul 2>nul
if %errorlevel%==0 (
  uv run --python 3.12 --with pyinstaller --with UnityPy --with numpy --with pillow --with tkinterdnd2 --with onnxruntime pyinstaller --noconfirm --clean --onefile --windowed --name DfmodPacker --add-data "template.unity3d;." --add-data "png.meta.template;." --add-data "src\Background image.png;src" --add-data "src\Editor background NEW.png;src" --add-data "src\PillarL.png;src" --add-data "src\PillarR.png;src" --add-data "src\Platform.png;src" --add-data "src\daggerfall.otf;src" --add-data "src\portrait_bg.png;src" --add-data "src\tray.png;src" --add-data "src\PlayerArrow.png;src" --add-data "src\dfui;src\dfui" --add-data "src\icon.ico;src" --add-data "src\Icon.png;src" --add-data "src\mouth;src\mouth" --icon "src\icon.ico" --collect-data UnityPy --collect-all tkinterdnd2 --hidden-import onnxruntime --collect-binaries onnxruntime dfmod_pack_gui.py
) else (
  py -3 -m pip install --user pyinstaller UnityPy numpy pillow onnxruntime
  py -3 -m PyInstaller --noconfirm --clean --onefile --windowed --name DfmodPacker --add-data "template.unity3d;." --add-data "png.meta.template;." --add-data "src\Background image.png;src" --add-data "src\Editor background NEW.png;src" --add-data "src\PillarL.png;src" --add-data "src\PillarR.png;src" --add-data "src\Platform.png;src" --add-data "src\daggerfall.otf;src" --add-data "src\portrait_bg.png;src" --add-data "src\tray.png;src" --add-data "src\PlayerArrow.png;src" --add-data "src\dfui;src\dfui" --add-data "src\icon.ico;src" --add-data "src\Icon.png;src" --add-data "src\mouth;src\mouth" --icon "src\icon.ico" --collect-data UnityPy --collect-all tkinterdnd2 --hidden-import onnxruntime --collect-binaries onnxruntime dfmod_pack_gui.py
)

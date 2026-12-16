@echo off
REM Gera dist\BolaDeNeve.exe (precisa do Python 3.10+ instalado no Windows)
python -m pip install --upgrade pyinstaller
python -m PyInstaller --onefile --windowed --name BolaDeNeve --icon icon.ico --add-data "icon.png;." bola_de_neve.py
echo.
echo Pronto: dist\BolaDeNeve.exe
pause

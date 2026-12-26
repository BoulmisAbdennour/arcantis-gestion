@echo off
REM ============================================================
REM  Construit app.exe (Gestion Arcantis) a partir des sources.
REM  A lancer UNE SEULE FOIS, sur un PC Windows avec Python installe
REM  (cela peut etre le PC de la reception lui-meme, ou un autre PC
REM  Windows ; l'exe produit fonctionne ensuite sans Python installe).
REM
REM  Pre-requis : Python 3.8 (le dernier compatible Windows 7),
REM  installe depuis https://www.python.org/downloads/release/python-3810/
REM  -> choisir "Windows x86 executable installer" (32 bits, compatible
REM  avec le plus de PC possibles) ou "Windows x86-64" si le PC est en
REM  64 bits. Cocher "Add Python to PATH" pendant l'installation.
REM ============================================================

setlocal
cd /d "%~dp0"

echo.
echo === 1/3 : Installation des dependances (openpyxl, PyInstaller) ===
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 goto :erreur

echo.
echo === 2/3 : Construction de l'executable avec PyInstaller ===
python -m PyInstaller --noconfirm --onefile --windowed --name "GestionArcantis" ^
    --icon "assets\icon.ico" --add-data "assets;assets" ^
    --collect-data sv_ttk --collect-data reportlab app.py
if errorlevel 1 goto :erreur

echo.
echo === 3/3 : Terminee ===
echo L'executable se trouve dans : dist\GestionArcantis.exe
echo.
echo Copiez ce seul fichier GestionArcantis.exe sur le PC de la reception
echo (par exemple sur le Bureau, ou dans un dossier dedie). Au premier
echo lancement, le programme proposera d'importer le classeur Excel.
echo.
pause
exit /b 0

:erreur
echo.
echo *** Une erreur s'est produite pendant la construction. ***
echo Verifiez que Python 3.8 est bien installe et accessible (python --version).
pause
exit /b 1

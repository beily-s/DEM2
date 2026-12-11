@echo off
setlocal
copy /b "DEM2_pakfiles_extracted.tar.gz.part001" "DEM2_pakfiles_extracted.tar.gz"
if errorlevel 1 exit /b 1
echo Package assembled. Open DEM2_pakfiles_extracted.tar.gz with 7-Zip.

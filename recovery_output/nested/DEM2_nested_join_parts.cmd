@echo off
setlocal
copy /b "DEM2_nested_organized.tar.gz.part001"+"DEM2_nested_organized.tar.gz.part002"+"DEM2_nested_organized.tar.gz.part003"+"DEM2_nested_organized.tar.gz.part004" "DEM2_nested_organized.tar.gz"
if errorlevel 1 exit /b 1
echo Package assembled. Open DEM2_nested_organized.tar.gz with 7-Zip.

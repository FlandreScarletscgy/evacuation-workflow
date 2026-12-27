@echo off
setlocal
cd /d "%~dp0\.."
if not exist c_engine\bin mkdir c_engine\bin

where x86_64-w64-mingw32-gcc >nul 2>nul
if errorlevel 1 (
    where gcc >nul 2>nul
    if errorlevel 1 (
        echo gcc not found. Install MSYS2 MinGW-w64.
        exit /b 1
    )
    gcc -O3 -fopenmp -static c_engine\src\ntca_c_engine.c -o c_engine\bin\ntca_c_engine.exe
    if errorlevel 1 goto failed
    gcc -O3 -fopenmp -static c_engine\src\ntca_traditional_ca.c -o c_engine\bin\ntca_traditional_ca.exe
) else (
    x86_64-w64-mingw32-gcc -O3 -fopenmp -static c_engine\src\ntca_c_engine.c -o c_engine\bin\ntca_c_engine.exe
    if errorlevel 1 goto failed
    x86_64-w64-mingw32-gcc -O3 -fopenmp -static c_engine\src\ntca_traditional_ca.c -o c_engine\bin\ntca_traditional_ca.exe
)

if errorlevel 1 (
    goto failed
)

echo built c_engine\bin\ntca_c_engine.exe
echo built c_engine\bin\ntca_traditional_ca.exe
exit /b 0

:failed
    echo build failed
    exit /b 1

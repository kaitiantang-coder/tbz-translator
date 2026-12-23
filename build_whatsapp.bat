@echo off
chcp 65001 >nul 2>nul
setlocal

cd /d "%~dp0"

echo ================================================
echo   tbz翻译器-WhatsApp 一键打包脚本
echo   （Selenium + Chrome 操作 web.whatsapp.com）
echo ================================================

rem ==== Detect a working Python (verify by actual execution) ====
set "PYCMD="
py -3 --version >nul 2>nul
if not errorlevel 1 set "PYCMD=py -3"
if not defined PYCMD (
    py --version >nul 2>nul
    if not errorlevel 1 set "PYCMD=py"
)
if not defined PYCMD (
    python --version >nul 2>nul
    if not errorlevel 1 set "PYCMD=python"
)
if not defined PYCMD (
    echo.
    echo [错误] 未找到可用的 Python，请先安装 Python 3.10+ 后重试。
    echo   方式1：https://www.python.org/downloads/ 下载安装，勾选 "Add python.exe to PATH"
    echo   方式2：Microsoft Store 搜索 "Python 3.12" 安装
    echo.
    pause
    exit /b 1
)
echo 已检测到 Python 环境：
%PYCMD% --version
echo.

echo [1/4] 清理旧的构建产物 ...
if exist build     rmdir /s /q build
if exist dist      rmdir /s /q dist
if exist tbz翻译器-WhatsApp.spec del /q tbz翻译器-WhatsApp.spec

echo [2/4] 安装依赖 ...
%PYCMD% -m pip install -r requirements.txt
if errorlevel 1 goto :error

echo [3/4] 使用 PyInstaller 打包（onefile + windowed）...
%PYCMD% -m PyInstaller --noconfirm --onefile --windowed ^
  --name "tbz翻译器-WhatsApp" ^
  --collect-data langdetect ^
  --hidden-import langdetect ^
  --hidden-import selenium ^
  --hidden-import pyperclip ^
  main_whatsapp.py
if errorlevel 1 goto :error

echo [4/4] 复制示例配置文件到 dist ...
if not exist "dist\config.ini" copy /y "config.ini" "dist\config.ini" >nul

echo.
echo ================================================
echo   打包成功！
echo   exe 位置: %~dp0dist\tbz翻译器-WhatsApp.exe
echo   说明: 首次运行自动打开 Chrome 打开 WhatsApp Web，
echo         扫码登录一次后（whatsapp_profile 目录）保持登录。
echo ================================================
pause
exit /b 0

:error
echo.
echo [错误] 打包失败，请检查上方错误信息。
pause
exit /b 1

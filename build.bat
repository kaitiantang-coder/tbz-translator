@echo off
chcp 65001 >nul 2>nul
setlocal

cd /d "%~dp0"

echo ================================================
echo   tbz翻译器 一键打包脚本
echo ================================================

rem ==== Detect a working Python (verify by actual execution,
rem      so the broken WindowsApps store alias is rejected) ====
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
    echo [错误] 未找到可用的 Python，请先安装 Python 3.10+ 后重试：
    echo   方式1：https://www.python.org/downloads/ 下载安装，勾选 "Add python.exe to PATH"
    echo   方式2：Microsoft Store 搜索 "Python 3.12" 安装
    echo   安装完成后重新运行本脚本。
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
if exist tbz翻译器.spec del /q tbz翻译器.spec

echo [2/4] 安装依赖 ...
%PYCMD% -m pip install -r requirements.txt
if errorlevel 1 goto :error

rem ---- wxauto 已从 PyPI 下架；按需使用本地源码 ----
%PYCMD% -c "import wxauto" >nul 2>nul
if not errorlevel 1 goto :have_wxauto

echo.
echo wxauto 未安装，尝试本地源码 ...
set "WXAUTO_ZIP="
for %%F in (wxauto*.zip) do if not defined WXAUTO_ZIP set "WXAUTO_ZIP=%%F"
if defined WXAUTO_ZIP (
    echo   [a] 从 %WXAUTO_ZIP% 安装 wxauto ...
    %PYCMD% -m pip install "%WXAUTO_ZIP%"
    goto :check_wxauto
)
if exist "wxauto\__init__.py" (
    echo   [b] 使用内置 wxauto 目录。
    goto :check_wxauto
)
echo   [c] 尝试 PyPI 安装 ...
%PYCMD% -m pip install wxauto
if errorlevel 1 (
    echo   [d] 尝试 git+https 安装 ...
    %PYCMD% -m pip install "git+https://github.com/cluic/wxauto.git"
)

:check_wxauto
%PYCMD% -c "import wxauto" >nul 2>nul
if errorlevel 1 goto :wxauto_error
echo wxauto 已就绪。
goto :continue_build

:have_wxauto
echo wxauto 已安装。

:continue_build
echo.

echo [3/4] 使用 PyInstaller 打包（onefile + windowed）...
%PYCMD% -m PyInstaller --noconfirm --onefile --windowed ^
  --name "tbz翻译器" ^
  --collect-data langdetect ^
  --hidden-import langdetect ^
  --hidden-import wxauto ^
  --hidden-import pyperclip ^
  --hidden-import win32gui ^
  --hidden-import win32con ^
  --hidden-import win32api ^
  --hidden-import comtypes ^
  main.py
if errorlevel 1 goto :error

echo [4/4] 复制示例配置文件到 dist ...
if not exist "dist\config.ini" copy /y "config.example.ini" "dist\config.ini" >nul

echo.
echo ================================================
echo   打包成功！
echo   exe 位置: %~dp0dist\tbz翻译器.exe
echo   说明: 首次运行会在 exe 所在目录自动生成 config.ini
echo ================================================
pause
exit /b 0

:wxauto_error
echo.
echo [错误] wxauto 不可用，请先获取源码：
echo   1. 浏览器打开 https://github.com/cluic/wxauto
echo   2. 点击绿色 Code 按钮，选择 Download ZIP
echo   3. 把 zip 放到本目录后重新运行 build.bat
echo      （文件名以 wxauto 开头即可，例如 wxauto-main.zip）
echo.
goto :error

:error
echo.
echo [错误] 打包失败，请检查上方错误信息。
pause
exit /b 1

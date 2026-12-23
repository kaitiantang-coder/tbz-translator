@echo off
chcp 65001 >nul 2>nul
echo ================================================
echo   启动 Edge 调试模式（供 tbz翻译器-WhatsApp 直连）
echo ================================================
echo.
echo 将关闭所有 Edge 窗口（请先保存未完成内容），
echo 然后以调试模式重新打开 Edge 并进入 WhatsApp Web。
echo.
pause

echo 正在关闭 Edge ...
taskkill /f /im msedge.exe >nul 2>nul
timeout /t 4 /nobreak >nul

echo 正在以调试端口 9222 启动 Edge ...
start "" "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --remote-debugging-port=9222 https://web.whatsapp.com
timeout /t 8 /nobreak >nul

echo.
echo ===== 端口验证（应看到 9222 的 LISTENING 行）=====
netstat -ano | findstr ":9222"
echo ================================================
echo 如果上面有 127.0.0.1:9222 的 LISTENING 行，说明调试模式已开启；
echo 然后在 Edge 里确认 WhatsApp Web 已登录，并运行 tbz翻译器。
echo 如果没有 LISTENING 行，请把本窗口内容反馈给我。
echo.
pause

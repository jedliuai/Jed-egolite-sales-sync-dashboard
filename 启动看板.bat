@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在启动 ChatGPT 代充经营分析看板 (http://127.0.0.1:8765) ...
echo （请保持本窗口开启；关闭此窗口会停止本地服务和“一键同步”功能）
start "" cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:8765"
python server.py
pause

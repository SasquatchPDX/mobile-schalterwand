@echo off
setlocal
title UNTER DRUCK - Pi Wi-Fi
set "SSH_ASKPASS=%USERPROFILE%\.ssh\unter-druck-test.wifi.cmd"
set "SSH_ASKPASS_REQUIRE=force"
set "DISPLAY=localhost:0"
set "config=%USERPROFILE%\.ssh\unter-druck-test.wifi.conf"
if not exist "%config%" goto missing
if not exist "%SSH_ASKPASS%" goto missing
set "source="
for /f %%A in ('powershell.exe -NoProfile -Command "@((Get-NetIPAddress -InterfaceAlias 'Wi-Fi' -AddressFamily IPv4 -AddressState Preferred -ErrorAction SilentlyContinue).IPAddress)[0]"') do set "source=%%A"
if not defined source goto missing
if /i "%~1"=="check" (
    ssh.exe -F "%config%" -b "%source%" -T panel-wifi "hostname; date -Is; systemctl is-active unter-druck-soundboard"
    exit /b
)
ssh.exe -F "%config%" -b "%source%" panel-wifi
if errorlevel 1 pause
exit /b
:missing
echo Check the Wi-Fi connection and local Pi login files. See docs\INSTALL.md.
exit /b 1

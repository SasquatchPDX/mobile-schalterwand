@echo off
setlocal
title UNTER DRUCK - Sync Pi clock over USB-C
set "utc="
for /f %%T in ('powershell.exe -NoProfile -Command "[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()"') do set "utc=%%T"
if not defined utc exit /b 1
ssh.exe -o BatchMode=yes -o ConnectTimeout=8 -o IdentitiesOnly=yes -o ForwardAgent=no -o StrictHostKeyChecking=yes -o HostKeyAlias=unter-druck-test.local -i "%USERPROFILE%\.ssh\unter-druck-test" alien@10.12.194.1 "set -eu; delta=$((%utc% - $(date +%%s))); if [ $(timedatectl show -p NTPSynchronized --value) = no ] && { [ $delta -gt 3 ] || [ $delta -lt -3 ]; }; then sudo -n date -u -s @%utc% >/dev/null; fi; date -Ins"
if errorlevel 1 (
    echo Check the Pi USB connection and SSH key.
    pause
    exit /b 1
)

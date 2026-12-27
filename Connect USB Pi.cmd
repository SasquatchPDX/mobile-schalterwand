@echo off
setlocal
title UNTER DRUCK - Pi USB-C
ssh.exe -o ConnectTimeout=8 -o IdentitiesOnly=yes -o ForwardAgent=no -o StrictHostKeyChecking=yes -o HostKeyAlias=unter-druck-test.local -i "%USERPROFILE%\.ssh\unter-druck-test" alien@10.12.194.1
if errorlevel 1 pause

@echo off
title Tender Radar - production deploy
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy_live.ps1"

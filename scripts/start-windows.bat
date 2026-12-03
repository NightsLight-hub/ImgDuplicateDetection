@echo off
cd /d "%~dp0\.."
uv sync --frozen
uv run img-copy-detector

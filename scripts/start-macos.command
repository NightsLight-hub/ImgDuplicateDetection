#!/bin/zsh
cd "$(dirname "$0")/.."
uv sync --frozen
uv run img-copy-detector

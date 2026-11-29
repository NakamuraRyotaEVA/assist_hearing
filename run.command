#!/bin/bash
# Mac 用の起動ファイル（ダブルクリックで起動）
cd "$(dirname "$0")/.." || exit 1
python3 -m assist_hearing

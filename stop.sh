#!/bin/bash
# NeverNoteサーバー停止
"$HOME/.local/bin/tmux" kill-session -t nevernote 2>/dev/null
pkill -f "nevernote/venv/bin/python.*app.py" 2>/dev/null
pkill -f "cloudflared tunnel --url http://localhost:5000" 2>/dev/null
echo "停止しました"

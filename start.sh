#!/bin/bash
# NeverNoteサーバー起動：tmuxセッション「nevernote」内でFlaskとトンネルを起動する
DIR="$(cd "$(dirname "$0")" && pwd)"
TMUX="$HOME/.local/bin/tmux"

# 既存のセッション・プロセスを掃除
"$TMUX" kill-session -t nevernote 2>/dev/null
screen -S nevernote -X quit 2>/dev/null
pkill -f "nevernote/venv/bin/python.*app.py" 2>/dev/null
pkill -f "cloudflared tunnel --url http://localhost:5000" 2>/dev/null
sleep 1
rm -f "$DIR/tunnel.log"

# window 0 (app): Flaskアプリ / window 1 (tunnel): Cloudflareトンネル
"$TMUX" new-session -d -s nevernote -n app "$DIR/venv/bin/python" "$DIR/app.py"
"$TMUX" new-window -t nevernote -n tunnel "$HOME/.local/bin/cloudflared" tunnel --url http://localhost:5000 --logfile "$DIR/tunnel.log"

# 公開URLが発行されるまで待って表示
echo "起動中..."
for i in $(seq 1 30); do
    URL=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' "$DIR/tunnel.log" 2>/dev/null | head -1)
    if [ -n "$URL" ]; then
        echo "公開URL: $URL"
        exit 0
    fi
    sleep 1
done
echo "URLの取得がタイムアウトしました。tunnel.log を確認してください。"
exit 1

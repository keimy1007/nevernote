# インターネット公開手順（Ubuntu サーバー）

自宅の Ubuntu PC で NeverNote をインターネットに公開する手順です。

公開方法は2つあります。**方法A（Cloudflare Tunnel）がおすすめ**です。
ルーターのポート開放が不要で、自宅のIPアドレスも公開されず、HTTPS も自動で付きます。

| | 方法A: Cloudflare Tunnel | 方法B: DuckDNS + Caddy |
|---|---|---|
| ルーターのポート開放 | 不要 ◎ | 必要（80/443） |
| 独自ドメイン | 必要（年1000円程度〜） | 不要（無料サブドメイン） |
| 自宅IPの秘匿 | される ◎ | されない |
| HTTPS | 自動 | 自動（Let's Encrypt） |

---

## 共通: アプリのセットアップ

```sh
# 1. アプリを配置
cd ~
git clone https://github.com/keimy1007/nevernote.git
cd nevernote

# 2. 動作確認（Ctrl+C で停止）
python3 server.py
# → 同じPCのブラウザで http://localhost:5000 が開ければOK

# 3. systemd で常駐化
sudo cp deploy/nevernote.service /etc/systemd/system/
sudo nano /etc/systemd/system/nevernote.service
#   ↑ YOUR_LINUX_USER を自分のユーザー名に、
#     NEVERNOTE_INVITE_CODE=CHANGE_ME を好きな招待コードに変更

sudo systemctl daemon-reload
sudo systemctl enable --now nevernote
systemctl status nevernote   # active (running) ならOK
```

**招待コードについて**：公開すると誰でも登録画面に到達できるため、
`NEVERNOTE_INVITE_CODE` を設定して登録を招待制にしてください。
設定すると登録画面に招待コード欄が現れ、コードを知っている人だけが登録できます。

---

## 方法A: Cloudflare Tunnel（推奨）

前提：ドメインを1つ取得して Cloudflare に登録しておく
（Cloudflare Registrar なら取得も安い。無料プランでOK）。

```sh
# 1. cloudflared をインストール
curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb -o cloudflared.deb
sudo dpkg -i cloudflared.deb

# 2. Cloudflare にログイン（ブラウザが開くので認可する）
cloudflared tunnel login

# 3. トンネルを作成してドメインに割り当て
cloudflared tunnel create nevernote
cloudflared tunnel route dns nevernote note.example.com   # ←自分のドメインに変更

# 4. 設定ファイルを作成
sudo mkdir -p /etc/cloudflared
sudo tee /etc/cloudflared/config.yml > /dev/null <<'YAML'
tunnel: nevernote
credentials-file: /home/YOUR_LINUX_USER/.cloudflared/<トンネルID>.json
ingress:
  - hostname: note.example.com
    service: http://127.0.0.1:5000
  - service: http_status:404
YAML

# 5. 常駐化
sudo cloudflared service install
sudo systemctl enable --now cloudflared
```

→ `https://note.example.com` で世界中どこからでもアクセスできます。

**お試し用**：ドメインなしでも一時URLで試せます（PCを閉じるまで有効）:
```sh
cloudflared tunnel --url http://localhost:5000
# → https://ランダムな名前.trycloudflare.com が発行される
```

---

## 方法B: DuckDNS + Caddy（無料・ポート開放あり）

```sh
# 1. https://www.duckdns.org で無料サブドメイン（例: yourname.duckdns.org）を取得し、
#    表示されるトークンを使ってIP自動更新を設定
mkdir -p ~/duckdns
echo 'curl -s "https://www.duckdns.org/update?domains=yourname&token=あなたのトークン&ip="' > ~/duckdns/update.sh
chmod +x ~/duckdns/update.sh
crontab -e   # 以下の1行を追加（5分ごとにIPを更新）
# */5 * * * * ~/duckdns/update.sh >/dev/null 2>&1

# 2. Caddy をインストール（HTTPSを自動でやってくれるWebサーバー）
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update && sudo apt install -y caddy

# 3. 設定を反映
sudo cp deploy/Caddyfile /etc/caddy/Caddyfile
sudo nano /etc/caddy/Caddyfile   # yourname.duckdns.org を自分のものに変更
sudo systemctl reload caddy

# 4. ルーターの管理画面で、外部の 80番・443番ポートを
#    この Ubuntu PC の 80番・443番に転送（ポートフォワーディング）する
```

→ `https://yourname.duckdns.org` でアクセスできます。

---

## セキュリティチェックリスト

- [ ] `NEVERNOTE_INVITE_CODE` を設定した（登録を招待制にする）
- [ ] `HOST=127.0.0.1` になっている（プロキシを経由せず直接5000番に触れない）
- [ ] Ubuntu を自動更新にしている（`sudo apt install unattended-upgrades`）
- [ ] `data/` フォルダを定期バックアップしている（下記参照）

アプリ側の対策（実装済み）：パスワードのPBKDF2ハッシュ化、
ログイン失敗5回で10分ロック、リクエストサイズ制限(15MB)、
`data/` への直接アクセス遮断、HTTPS時のSecureクッキー。

## データのバックアップ

メモとアカウントは全て `data/` と `image/` に入っています。cron で日次バックアップ推奨:

```sh
crontab -e   # 以下を追加（毎日3時にバックアップ、7日分保持）
# 0 3 * * * tar czf ~/nevernote_backup_$(date +\%w).tar.gz -C ~/nevernote data image
```

## 運用コマンド

```sh
systemctl status nevernote          # 状態確認
sudo systemctl restart nevernote    # 再起動
journalctl -u nevernote -f          # ログを見る
cd ~/nevernote && git pull && sudo systemctl restart nevernote   # アプリ更新
```

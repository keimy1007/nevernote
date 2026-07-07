#! /usr/bin/env python3
import datetime
import os
import random

from flask import Flask, request, send_from_directory

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEXT_DIR = os.path.join(BASE_DIR, "text")
IMAGE_DIR = os.path.join(BASE_DIR, "image")

# 書き込み先はこの3ファイルに限定する（任意ファイル書き込み防止）
NOTE_FILES = {
    "text/note1.txt": os.path.join(TEXT_DIR, "note1.txt"),
    "text/note2.txt": os.path.join(TEXT_DIR, "note2.txt"),
    "text/note3.txt": os.path.join(TEXT_DIR, "note3.txt"),
}

app = Flask(__name__)


@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/search.html")
def search_page():
    return send_from_directory(BASE_DIR, "search.html")


@app.route("/stylesheet.css")
def stylesheet():
    return send_from_directory(BASE_DIR, "stylesheet.css")


@app.route("/image/<path:filename>")
def image_file(filename):
    return send_from_directory(IMAGE_DIR, filename)


@app.route("/notes", methods=["GET", "POST"])
def notes():
    form = request.values

    # 日付の取得
    today = datetime.datetime.today()
    date = str(today.year) + "/" + str(today.month) + "/" + str(today.day)

    # HTMLの入力フォームを受け取る
    LOG_FILE = NOTE_FILES.get(form.get("file", "text/note1.txt"),
                              NOTE_FILES["text/note1.txt"])
    name = form.get("name", "").strip()
    contents = form.get("contents", "").replace("\n", "<br>").split()
    contents = " ".join(contents)
    search = form.get("search", "").strip()
    mode = form.get("mode", "and")
    img = form.get("img", 0)
    reverse = form.get("reverse", 0)
    shuffle = form.get("shuffle", 0)

    # 画像操作
    # アップロードされた画像をimage/ディレクトリに保存する
    img_path = ""
    upload = request.files.get("img_path")
    if upload is not None and upload.filename != "" and name != "" and contents != "":
        img_name = "img" + today.strftime("%Y%m%d%H%M%S") + ".jpg"
        os.makedirs(IMAGE_DIR, exist_ok=True)
        upload.save(os.path.join(IMAGE_DIR, img_name))
        img_path = "/image/" + img_name
    # 画像削除コマンド（image/ディレクトリ内のみ削除できる）
    if "image/" in search:
        img_name = os.path.basename(search.split("image/")[1])
        target = os.path.join(IMAGE_DIR, img_name)
        if os.path.isfile(target):
            os.remove(target)
        search = ""

    # ログファイルを破壊的に変更する
    # ログ上書き：aは追記。これをwにすると全部リセットされてしまうので非推奨
    with open(LOG_FILE, mode="a") as f:
        if name != "" and contents != "":
            names = name.split()
            for i in range(len(names)): names[i] = "@" + names[i]
            name = " ".join(names)
            if img_path != "": f.write("【 " + name + " 】@" + date + "<br>" + contents + "<br><img src='" + img_path + "'>" + "\n")
            else: f.write("【 " + name + " 】@" + date + "<br>" + contents + "\n")

    # removeコマンド：こちらはwで上書きとする。これをaにすると記載が倍々に増えてしまう。
    if "rm" in search:
        try:
            search = int(search.replace("rm", "").strip()) - 1
            if search < 0: search = ""
            with open(LOG_FILE, mode="r")as f:
                lines = f.readlines(); lines.pop(search)
            with open(LOG_FILE, mode="w")as f:
                f.writelines(lines)
        except: pass
        if type(search) == int: search = ""
    # ¥¥コマンド：¥を全て削除
    if "¥¥" in search:
        with open(LOG_FILE, mode="r")as f: lines = f.readlines()
        with open(LOG_FILE, mode="w")as f:
            ans = []
            for line in lines: ans.append(line.replace("¥", ""))
            f.writelines(ans)
        search = ""
    # ¥コマンド：こちらはwで上書きとする。これをaにすると記載が倍々に増えてしまう。
    if "¥" in search:
        try:
            search = int(search.replace("¥", "").strip()) - 1
            with open(LOG_FILE, mode="r")as f:
                lines = f.readlines(); lines[search] = "¥" + lines[search]
            with open(LOG_FILE, mode="w")as f: f.writelines(lines)
        except: pass
        if type(search) == int: search = "¥"

    # HTML定型文
    head = """
        <meta charset="UTF-8">
        <title>Nevernote</title>
        <link href="/stylesheet.css" rel="stylesheet" type="text/css"></link>
        <script src="https://ajax.googleapis.com/ajax/libs/jquery/1.11.1/jquery.min.js"></script>
        """
    body = """
        <body name="main" style="background:skyblue ; font-size:15"></body>
           """

    # ここから検索アルゴリズム
    # index付加したlinesリストを用意
    with open(LOG_FILE, mode="r", encoding="utf-8") as f:
        lines = []; i = 1
        for line in f: line = "@" + str("{0:03d}".format(i)) + " " + line; lines.append(line); i += 1
    lines.reverse()

    # 出力用のanssリストを用意
    anss = []

    # 空白：直近10表示
    if search == "": anss = lines[:10]

    # allコマンド：全表示
    elif "all" in search: anss = lines

    # and検索
    elif mode == "and":
        searches = search.split()  # 空白区切でsearchesリストに格納
        for line in lines:
            flag = True
            for search in searches:
                if search in line: line = line.replace(search, "<a>" + search + "</a>")
                else: flag = False; break
            if flag: anss.append(line)

    # or検索：imgコマンド対応
    elif mode == "or":
        searches = search.split()  # 空白区切でsearchesリストに格納
        for line in lines:
            flag = False
            for search in searches:
                if search in line: line = line.replace(search, "<a>" + search + "</a>"); flag = True
            if flag: anss.append(line)

    # img
    if img: anss = [ans for ans in anss if "img" in ans]
    # shuffle
    if shuffle: random.shuffle(anss); anss = anss[:10]
    # reverse
    elif reverse: anss.reverse()

    # 出力
    out = [head, body]
    total = len(lines); hit = len(anss)
    out.append("ヒット数：" + str(hit) + " / " + str(total))
    cnt = 1
    for ans in anss: out.append("<hr> <a>" + str(cnt) + "/" + str(hit) + "</a> " + ans); cnt += 1
    return "\n".join(out)


if __name__ == "__main__":
    app.run(port=5000, debug=False)

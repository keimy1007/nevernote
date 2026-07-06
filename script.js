/* NeverNote frontend — 依存ライブラリなしの素のJS */
(() => {
    "use strict";

    const BOOKS = ["note1", "note2", "note3"];
    const state = {
        user: null,
        book: localStorage.getItem("nevernote.book") || "note1",
        notes: [],
        shuffled: null, // シャッフル結果(id順の配列)。null なら通常表示
    };

    const $ = (sel) => document.querySelector(sel);

    // ---- toast ------------------------------------------------------
    let toastTimer;
    function toast(message) {
        const el = $("#toast");
        el.textContent = message;
        el.classList.add("show");
        clearTimeout(toastTimer);
        toastTimer = setTimeout(() => el.classList.remove("show"), 2500);
    }

    // ---- api --------------------------------------------------------
    async function api(path, options) {
        const res = await fetch(path, options);
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            if (res.status === 401 && state.user) showAuth(); // セッション切れ
            throw new Error(data.error || res.statusText);
        }
        return data;
    }

    function postJSON(path, body, method = "POST") {
        return api(path, {
            method,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
        });
    }

    async function loadNotes() {
        const data = await api(`/api/notes?book=${state.book}`);
        state.notes = data.notes;
        render();
    }

    // ---- auth ---------------------------------------------------------
    function showAuth() {
        state.user = null;
        $("#auth").classList.remove("hidden");
        $("#app").classList.add("hidden");
        $("#books").classList.add("hidden");
        $("#user-area").classList.add("hidden");
        $("#auth-user").focus();
    }

    function showApp() {
        $("#auth").classList.add("hidden");
        $("#app").classList.remove("hidden");
        $("#books").classList.remove("hidden");
        $("#user-area").classList.remove("hidden");
        $("#user-name").textContent = state.user;
        $("#auth-error").textContent = "";
        $("#auth-form").reset();
    }

    async function authenticate(path) {
        const username = $("#auth-user").value.trim();
        const password = $("#auth-pass").value;
        if (!username || !password) {
            $("#auth-error").textContent = "ユーザー名とパスワードを入力してください";
            return;
        }
        try {
            const body = { username, password };
            if (path === "/api/register") body.invite = $("#auth-invite").value.trim();
            const data = await postJSON(path, body);
            state.user = data.user;
            state.shuffled = null;
            showApp();
            renderBooks();
            await loadNotes();
            toast(path === "/api/register" ? "アカウントを作成しました" : "ログインしました");
        } catch (e) {
            $("#auth-error").textContent = e.message;
        }
    }

    $("#auth-form").addEventListener("submit", (e) => {
        e.preventDefault();
        authenticate("/api/login");
    });
    $("#register-btn").addEventListener("click", () => authenticate("/api/register"));

    $("#logout-btn").addEventListener("click", async () => {
        try { await postJSON("/api/logout", {}); } catch { /* 失敗しても画面は戻す */ }
        state.notes = [];
        showAuth();
        toast("ログアウトしました");
    });

    // ---- notebook tabs ----------------------------------------------
    function renderBooks() {
        const nav = $("#books");
        nav.innerHTML = "";
        for (const book of BOOKS) {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "book-tab" + (book === state.book ? " active" : "");
            btn.textContent = book;
            btn.addEventListener("click", () => {
                state.book = book;
                state.shuffled = null;
                localStorage.setItem("nevernote.book", book);
                renderBooks();
                loadNotes().catch((e) => toast(e.message));
            });
            nav.appendChild(btn);
        }
    }

    // ---- search / filter --------------------------------------------
    function visibleNotes() {
        const query = $("#search-input").value.trim();
        const mode = document.querySelector('input[name="mode"]:checked').value;
        const words = query.split(/\s+/).filter(Boolean);

        let notes = state.notes.slice();

        if (words.length) {
            notes = notes.filter((note) => {
                const haystack = (note.content + " " + note.tags.join(" ")).toLowerCase();
                const test = (w) => haystack.includes(w.toLowerCase());
                return mode === "and" ? words.every(test) : words.some(test);
            });
        }
        if ($("#filter-img").checked) notes = notes.filter((n) => n.image);
        if ($("#filter-bookmark").checked) notes = notes.filter((n) => n.bookmarked);

        notes.reverse(); // 新しい順が基本
        if ($("#filter-reverse").checked) notes.reverse();

        if (state.shuffled) {
            const order = new Map(state.shuffled.map((id, i) => [id, i]));
            notes = notes.filter((n) => order.has(n.id));
            notes.sort((a, b) => order.get(a.id) - order.get(b.id));
        }
        return { notes, words };
    }

    // ---- rendering ---------------------------------------------------
    function highlight(text, words) {
        let escaped = text
            .replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
        for (const word of words) {
            const safe = word
                .replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;")
                .replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
            escaped = escaped.replace(new RegExp(safe, "gi"), (m) => `<mark>${m}</mark>`);
        }
        return escaped.replaceAll("\n", "<br>");
    }

    function render() {
        const { notes, words } = visibleNotes();
        $("#hit-count").textContent = `${notes.length} / ${state.notes.length} 件`;

        const container = $("#notes");
        container.innerHTML = "";

        if (!notes.length) {
            const empty = document.createElement("p");
            empty.className = "empty";
            empty.textContent = state.notes.length
                ? "条件に一致するメモはありません"
                : "まだメモがありません。上のフォームから最初のメモを書いてみましょう。";
            container.appendChild(empty);
            return;
        }

        for (const note of notes) {
            const card = document.createElement("article");
            card.className = "note" + (note.bookmarked ? " bookmarked" : "");

            const head = document.createElement("div");
            head.className = "note-head";

            const meta = document.createElement("div");
            meta.className = "note-meta";
            const date = document.createElement("span");
            date.className = "note-date";
            date.textContent = note.date;
            meta.appendChild(date);
            for (const tag of note.tags) {
                const chip = document.createElement("button");
                chip.type = "button";
                chip.className = "tag";
                chip.textContent = "@" + tag;
                chip.title = "このタグで検索";
                chip.addEventListener("click", () => {
                    $("#search-input").value = tag;
                    state.shuffled = null;
                    render();
                });
                meta.appendChild(chip);
            }

            const actions = document.createElement("div");
            actions.className = "note-actions";

            const star = document.createElement("button");
            star.type = "button";
            star.className = "icon-btn star" + (note.bookmarked ? " on" : "");
            star.textContent = note.bookmarked ? "★" : "☆";
            star.title = "ブックマーク";
            star.addEventListener("click", async () => {
                try {
                    const updated = await postJSON(`/api/notes/${note.id}`, {
                        book: state.book, bookmarked: !note.bookmarked,
                    }, "PATCH");
                    note.bookmarked = updated.bookmarked;
                    render();
                } catch (e) { toast(e.message); }
            });

            const del = document.createElement("button");
            del.type = "button";
            del.className = "icon-btn danger";
            del.textContent = "✕";
            del.title = "削除";
            del.addEventListener("click", async () => {
                if (!confirm("このメモを削除しますか？")) return;
                try {
                    await api(`/api/notes/${note.id}?book=${state.book}`, { method: "DELETE" });
                    state.notes = state.notes.filter((n) => n.id !== note.id);
                    render();
                    toast("削除しました");
                } catch (e) { toast(e.message); }
            });

            actions.append(star, del);
            head.append(meta, actions);
            card.appendChild(head);

            if (note.content) {
                const body = document.createElement("div");
                body.className = "note-body";
                body.innerHTML = highlight(note.content, words);
                card.appendChild(body);
            }

            if (note.image) {
                const img = document.createElement("img");
                img.className = "note-image";
                img.src = "/" + note.image;
                img.alt = "添付画像";
                img.loading = "lazy";
                card.appendChild(img);
            }

            container.appendChild(card);
        }
    }

    // ---- compose ------------------------------------------------------
    function readImage(file) {
        return new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve({
                name: file.name,
                data: reader.result.split(",")[1], // data:...;base64, を剥がす
            });
            reader.onerror = reject;
            reader.readAsDataURL(file);
        });
    }

    function resetCompose() {
        $("#compose-form").reset();
        $("#compose-image-label").textContent = "画像を添付";
    }

    $("#compose-image").addEventListener("change", (e) => {
        const file = e.target.files[0];
        $("#compose-image-label").textContent = file ? file.name : "画像を添付";
    });

    $("#compose-reset").addEventListener("click", resetCompose);

    $("#compose-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const content = $("#compose-content").value.trim();
        const file = $("#compose-image").files[0];
        if (!content && !file) { toast("内容か画像を入力してください"); return; }
        try {
            const body = {
                book: state.book,
                tags: $("#compose-tags").value,
                content,
            };
            if (file) body.image = await readImage(file);
            const note = await postJSON("/api/notes", body);
            state.notes.push(note);
            state.shuffled = null;
            resetCompose();
            render();
            toast("保存しました");
        } catch (err) { toast(err.message); }
    });

    // ---- search / filter events ----------------------------------------
    const rerender = () => { state.shuffled = null; render(); };
    $("#search-input").addEventListener("input", rerender);
    for (const el of document.querySelectorAll('input[name="mode"]')) {
        el.addEventListener("change", rerender);
    }
    for (const id of ["#filter-img", "#filter-bookmark", "#filter-reverse"]) {
        $(id).addEventListener("change", rerender);
    }

    $("#shuffle-btn").addEventListener("click", () => {
        state.shuffled = null;
        const { notes } = visibleNotes();
        for (let i = notes.length - 1; i > 0; i--) {
            const j = Math.floor(Math.random() * (i + 1));
            [notes[i], notes[j]] = [notes[j], notes[i]];
        }
        state.shuffled = notes.slice(0, 10).map((n) => n.id);
        render();
    });

    $("#clear-bookmarks-btn").addEventListener("click", async () => {
        if (!confirm("このノートブックのブックマークを全て解除しますか？")) return;
        try {
            await postJSON("/api/bookmarks/clear", { book: state.book });
            for (const note of state.notes) note.bookmarked = false;
            render();
            toast("ブックマークを解除しました");
        } catch (e) { toast(e.message); }
    });

    // ---- init -----------------------------------------------------------
    (async () => {
        try {
            const cfg = await api("/api/config");
            if (cfg.invite_required) $("#auth-invite").classList.remove("hidden");
        } catch { /* 旧サーバーでも動くように無視 */ }
        try {
            const data = await api("/api/me");
            state.user = data.user;
            showApp();
            renderBooks();
            await loadNotes();
        } catch {
            showAuth();
        }
    })();
})();

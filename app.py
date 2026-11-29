"""新規受注ヒアリング補助ツール（ローカル GUI）。"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import traceback
import urllib.request
import webbrowser
from pathlib import Path
from tkinter import BooleanVar, PhotoImage, StringVar, Text, Tk, messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText

from assist_hearing import research
from assist_hearing.analysis import analyze
from assist_hearing.gdocs import create_sheet
from assist_hearing.questions import build_plan, counts, is_unknown
from assist_hearing.report import build_sheets

BASE = Path(__file__).resolve().parent
CONFIG = BASE / "config.json"
ICON = BASE / "icon.ico"
APP_NAME = "ヒアリング補助"
USER_DIR = (Path(os.environ["APPDATA"]) if os.environ.get("APPDATA") else Path.home() / "Library" / "Application Support") / "assist_hearing"


def set_app_id() -> None:
    """タスクバーで Python ではなく専用アイコンを出す（ウィンドウを作る前に呼ぶ）。"""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("funfirm.assist_hearing")
        except Exception:
            pass


def setup_windows() -> None:
    """初回だけデスクトップにショートカット（専用アイコン付き）を作る。"""
    if os.name != "nt":
        return
    mark = USER_DIR / ".shortcut_created"
    if mark.exists():
        return
    pyw = Path(sys.executable).with_name("pythonw.exe")
    ps = (
        "$d=[Environment]::GetFolderPath('Desktop');"
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d $env:AH_NAME));"
        "$s.TargetPath=$env:AH_TARGET;$s.Arguments='-m assist_hearing';"
        "$s.WorkingDirectory=$env:AH_DIR;$s.IconLocation=$env:AH_ICON;$s.Save()"
    )
    env = dict(os.environ, AH_NAME=f"{APP_NAME}.lnk", AH_TARGET=str(pyw if pyw.exists() else sys.executable),
               AH_DIR=str(BASE.parent), AH_ICON=str(ICON))
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, capture_output=True,
                           timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        if r.returncode == 0:
            USER_DIR.mkdir(parents=True, exist_ok=True)
            mark.touch()
    except Exception:
        pass
CATEGORY_CHOICES = ["（自動判定）"] + research.CATEGORIES


def load_config() -> dict:
    if not CONFIG.exists():  # 初回: 見本から作り、合言葉を自動で決める
        import secrets
        cfg = json.loads((BASE / "config.example.json").read_text(encoding="utf-8"))
        cfg["gas_secret"] = secrets.token_urlsafe(24)
        save_config(cfg)
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def save_config(cfg: dict) -> None:
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def resolve(p: str) -> Path:
    path = Path(p)
    return path if path.is_absolute() else BASE / path


GAS_VERSION = 2  # gas/Code.gs の VERSION と合わせる


def gas_info(url: str) -> dict:
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            d = json.loads(r.read().decode("utf-8"))
            return d if d.get("ping") == "assist_hearing" else {}
    except Exception:
        return {}


def gas_ok(url: str) -> bool:
    return bool(gas_info(url))


def check_gas(cfg: dict) -> None:
    url = cfg.get("gas_url", "")
    if not url:
        raise RuntimeError("Google出力先が未設定です。「Google出力先を設定」から設定してください。")
    info = gas_info(url)
    if not info:
        raise RuntimeError("Google出力先（Apps Script）に接続できません。")
    if info.get("version") != GAS_VERSION:
        raise RuntimeError("Apps Script が古い版です。gas/Code.gs を貼り直して保存し、"
                           "「デプロイ」→「デプロイを管理」→ 鉛筆 → バージョン「新バージョン」→「デプロイ」"
                           "をしてください（URLは変わりません）。")


def run_pipeline(inp: dict, refresh: bool, log) -> str:
    """inp: name, category, person, minutes, project, issues, known"""
    cfg = load_config()
    check_gas(cfg)  # 調査（数分）の前に出力先を確認する
    cache = resolve(cfg["cache_dir"])
    record = research.investigate(inp["name"], "", inp["category"], cfg["model"], cache, refresh, log)
    record = dict(record, facts=dict(record["facts"]))
    if inp["category"]:
        record["facts"]["org_category"] = inp["category"]
    a = analyze(record["facts"], cfg["budget_rules"], int(record["researched_on"][:4]))
    log(f"規模: {a['scale']['label']} / 立ち位置: {a['position']['label']}")

    plan_inp = {k: inp[k] for k in ("name", "person", "minutes", "project", "issues", "known")}
    plan = build_plan(plan_inp, record, a, cfg["model"], cache, refresh, log)
    inp = dict(inp, guessed=is_unknown(inp["issues"]))
    log(f"質問 {len(plan['questions'])}問（必須 {plan['must']}問）")

    log("Googleスプレッドシートを作成中…")
    title = f"深掘りヒアリング_{record['facts'].get('official_name') or inp['name']}_{record['researched_on']}"
    return create_sheet(title, build_sheets(inp, record, a, plan), cfg.get("gas_url", ""), cfg.get("gas_secret", ""))


NAVY, BLUE, ORANGE = "#14345c", "#2678ba", "#f3a623"
BG, CARD, LINE = "#f3f5f8", "#ffffff", "#dde3ea"
TEXT, MUTED, OK, NG = "#1f2937", "#6b7280", "#1e8e3e", "#c5221f"
FONT = "Yu Gothic UI" if sys.platform == "win32" else "Hiragino Sans"

ISSUES_HINT = "例）\n・判断に迷ったときに相談相手がおらず、決めるまで時間がかかる\n・年1回の発注作業を忘れることがある"
KNOWN_HINT = "例）\n・売上は約3000万円（前回聞いた）\n・直売所は自分の店\n・社長はあまり現場に出ていない"


class HintText(Text):
    """記入例をうっすら表示するテキスト欄。"""

    def __init__(self, master, hint: str, **kw):
        super().__init__(master, **kw)
        self.hint, self.showing = hint, False
        self.bind("<FocusIn>", lambda e: self._clear())
        self.bind("<FocusOut>", lambda e: self._show())
        self._show()

    def _show(self):
        if not super().get("1.0", "end").strip():
            self.insert("1.0", self.hint)
            self.configure(fg=MUTED)
            self.showing = True

    def _clear(self):
        if self.showing:
            self.delete("1.0", "end")
            self.configure(fg=TEXT)
            self.showing = False

    def value(self) -> str:
        return "" if self.showing else super().get("1.0", "end").strip()


class App:
    def __init__(self, root: Tk):
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.last_link = None
        root.title(APP_NAME)
        try:
            if sys.platform == "win32" and ICON.exists():
                root.iconbitmap(default=str(ICON))
            elif (BASE / "icon.png").exists():
                self._icon = PhotoImage(file=str(BASE / "icon.png"))
                root.iconphoto(True, self._icon)
        except Exception:
            pass
        threading.Thread(target=setup_windows, daemon=True).start()
        root.geometry("820x800")
        root.minsize(680, 640)
        root.configure(bg=BG)
        self._style()

        self._header()
        body = ttk.Frame(root, style="Bg.TFrame", padding=(18, 14, 18, 14))
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        self._form(body)
        self._actions(body)

        root.bind("<Control-Return>", lambda e: self.run())
        threading.Thread(target=lambda: self.q.put(("status", research.login_status())), daemon=True).start()
        self.update_gstatus()
        root.after(100, self.poll)

    # ------------------------------------------------------------ layout
    def _style(self):
        st = ttk.Style(self.root)
        st.theme_use("clam")
        st.configure(".", font=(FONT, 10), background=BG, foreground=TEXT)
        st.configure("Bg.TFrame", background=BG)
        st.configure("Card.TFrame", background=CARD, relief="solid", borderwidth=1, bordercolor=LINE)
        st.configure("Plain.TFrame", background=CARD)
        st.configure("Head.TFrame", background=NAVY)
        st.configure("Head.TLabel", background=NAVY, foreground="white", font=(FONT, 16, "bold"))
        st.configure("Sub.TLabel", background=NAVY, foreground="#b9cbe0", font=(FONT, 9))
        st.configure("CardTitle.TLabel", background=CARD, foreground=NAVY, font=(FONT, 11, "bold"))
        st.configure("Field.TLabel", background=CARD, foreground=TEXT, font=(FONT, 10))
        st.configure("Hint.TLabel", background=CARD, foreground=MUTED, font=(FONT, 9))
        st.configure("Must.TLabel", background=CARD, foreground=BLUE, font=(FONT, 10, "bold"))
        st.configure("Log.TLabel", background=BG, foreground=MUTED, font=(FONT, 9))
        st.configure("TEntry", padding=6, fieldbackground="white", bordercolor=LINE)
        st.configure("TCombobox", padding=5, bordercolor=LINE)
        st.map("TCombobox", fieldbackground=[("readonly", "white")], selectbackground=[("readonly", "white")],
               selectforeground=[("readonly", TEXT)])
        st.configure("TSpinbox", padding=5, bordercolor=LINE)
        st.configure("Card.TCheckbutton", background=BG, foreground=TEXT)
        st.map("Card.TCheckbutton", background=[("active", BG)])
        st.configure("Chip.TButton", font=(FONT, 9, "bold"), padding=(10, 4), background="#1f4673",
                     foreground="white", borderwidth=0)
        st.map("Chip.TButton", background=[("active", "#2a5a8f")])
        st.configure("Primary.TButton", font=(FONT, 12, "bold"), padding=(10, 10), background=ORANGE,
                     foreground="white", borderwidth=0)
        st.map("Primary.TButton", background=[("disabled", "#c9cdd3"), ("active", "#e0951a")])
        st.configure("Ghost.TButton", font=(FONT, 10), padding=(10, 8), background=CARD, foreground=BLUE,
                     bordercolor=LINE)
        st.map("Ghost.TButton", foreground=[("disabled", "#b0b6bd")], background=[("active", "#eef4fb")])
        st.configure("Blue.Horizontal.TProgressbar", background=BLUE, troughcolor=LINE, borderwidth=0, thickness=4)

    def _header(self):
        head = ttk.Frame(self.root, style="Head.TFrame", padding=(18, 12))
        head.pack(fill="x")
        left = ttk.Frame(head, style="Head.TFrame")
        left.pack(side="left")
        png = BASE / "icon.png"
        if png.exists():
            self._logo = PhotoImage(file=str(png)).subsample(6)
            ttk.Label(left, image=self._logo, background=NAVY).pack(side="left", padx=(0, 12))
        titles = ttk.Frame(left, style="Head.TFrame")
        titles.pack(side="left")
        ttk.Label(titles, text=APP_NAME, style="Head.TLabel").pack(anchor="w")
        ttk.Label(titles, text="把握済みの課題を、限られた時間で深掘りする質問を作ります",
                  style="Sub.TLabel").pack(anchor="w")

        right = ttk.Frame(head, style="Head.TFrame")
        right.pack(side="right")
        self.claude_btn = ttk.Button(right, text="Claude：確認中…", style="Chip.TButton", command=self.login)
        self.claude_btn.pack(anchor="e", pady=(0, 4))
        self.gas_btn = ttk.Button(right, text="出力先：確認中…", style="Chip.TButton", command=self.set_gas)
        self.gas_btn.pack(anchor="e")

    def _card(self, parent, row, title) -> ttk.Frame:
        card = ttk.Frame(parent, style="Card.TFrame", padding=(16, 12))
        card.grid(row=row, column=0, sticky="nsew", pady=(0, 12))
        ttk.Label(card, text=title, style="CardTitle.TLabel").grid(row=0, column=0, columnspan=4, sticky="w",
                                                                    pady=(0, 8))
        return card

    def _field(self, card, r, c, label, widget, span=1, hint=None):
        ttk.Label(card, text=label, style="Field.TLabel").grid(row=r, column=c, sticky="w", pady=(4, 2))
        widget.grid(row=r + 1, column=c, columnspan=span, sticky="ew", padx=(0, 12 if c == 0 and span == 1 else 0))
        if hint:
            ttk.Label(card, text=hint, style="Hint.TLabel").grid(row=r + 2, column=c, columnspan=span, sticky="w")

    def _form(self, body):
        self.name, self.person, self.project = StringVar(), StringVar(), StringVar()
        self.minutes = StringVar(value="60")
        self.category = StringVar(value=CATEGORY_CHOICES[0])
        self.refresh = BooleanVar(value=False)
        self.must_text = StringVar()

        c1 = self._card(body, 0, "相手と案件")
        c1.columnconfigure(0, weight=1)
        c1.columnconfigure(1, weight=1)
        self._field(c1, 1, 0, "団体名 *", ttk.Entry(c1, textvariable=self.name))
        self._field(c1, 1, 1, "種別", ttk.Combobox(c1, textvariable=self.category, values=CATEGORY_CHOICES,
                                                   state="readonly"))
        self._field(c1, 4, 0, "話を聞く相手（立場・現場に出ているか など）", ttk.Entry(c1, textvariable=self.person))
        tbox = ttk.Frame(c1, style="Plain.TFrame")
        ttk.Spinbox(tbox, textvariable=self.minutes, from_=15, to=180, increment=15, width=6).pack(side="left")
        ttk.Label(tbox, text="分", style="Field.TLabel").pack(side="left", padx=(4, 12))
        ttk.Label(tbox, textvariable=self.must_text, style="Must.TLabel").pack(side="left")
        self._field(c1, 4, 1, "ヒアリング時間", tbox)
        self._field(c1, 7, 0, "想定案件", ttk.Entry(c1, textvariable=self.project), span=2,
                    hint="例）直売所の売上と日報をもとに、経営の相談に答えるAI")
        self.minutes.trace_add("write", lambda *a: self._update_must())
        self._update_must()

        c2 = self._card(body, 1, "課題とメモ")
        c2.columnconfigure(0, weight=1)
        c2.columnconfigure(1, weight=1)
        body.rowconfigure(1, weight=1)
        opts = dict(height=7, wrap="word", font=(FONT, 10), relief="flat", borderwidth=0,
                    highlightthickness=1, highlightcolor=BLUE, highlightbackground=LINE, padx=8, pady=6)
        self.issues = HintText(c2, ISSUES_HINT, **opts)
        self.known = HintText(c2, KNOWN_HINT, **opts)
        self._field(c2, 1, 0, "把握済みの課題 *（分からなければ「なし」）", self.issues)
        self._field(c2, 1, 1, "分かっていること・前回のメモ（聞かずに済ませる）", self.known)
        c2.rowconfigure(2, weight=1)
        self.issues.grid_configure(sticky="nsew")
        self.known.grid_configure(sticky="nsew")

    def _actions(self, body):
        bar = ttk.Frame(body, style="Bg.TFrame")
        bar.grid(row=2, column=0, sticky="ew")
        bar.columnconfigure(0, weight=1)
        self.run_btn = ttk.Button(bar, text="深掘り質問を作成  （Ctrl+Enter）", style="Primary.TButton",
                                  command=self.run)
        self.run_btn.grid(row=0, column=0, sticky="ew")
        self.open_btn = ttk.Button(bar, text="結果を開く", style="Ghost.TButton", state="disabled",
                                   command=lambda: self.last_link and webbrowser.open(self.last_link))
        self.open_btn.grid(row=0, column=1, padx=(10, 0), sticky="ns")
        self.progress = ttk.Progressbar(bar, mode="indeterminate", style="Blue.Horizontal.TProgressbar")
        self.progress.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.progress.grid_remove()

        foot = ttk.Frame(body, style="Bg.TFrame")
        foot.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        foot.columnconfigure(1, weight=1)
        ttk.Checkbutton(foot, text="保存済みの結果を使わず作り直す", variable=self.refresh,
                        style="Card.TCheckbutton").grid(row=0, column=0, sticky="w")
        self.state_text = StringVar(value="準備完了")
        ttk.Label(foot, textvariable=self.state_text, style="Log.TLabel").grid(row=0, column=1, sticky="e")

        self.log_box = ScrolledText(body, height=5, state="disabled", font=(FONT, 9), relief="flat",
                                    background="#eef1f5", foreground=MUTED, borderwidth=0, padx=8, pady=6)
        self.log_box.grid(row=4, column=0, sticky="ew", pady=(8, 0))

    def _update_must(self):
        try:
            must, total = counts(max(15, int(self.minutes.get())))
            self.must_text.set(f"→ 必須 {must}問 ＋ 余裕があれば {total - must}問")
        except ValueError:
            self.must_text.set("")

    # ------------------------------------------------------------ events
    def log(self, msg: str):
        self.q.put(("log", msg))

    def poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self.state_text.set(val[:60])
                    self.log_box.configure(state="normal")
                    self.log_box.insert("end", val + "\n")
                    self.log_box.see("end")
                    self.log_box.configure(state="disabled")
                elif kind == "status":
                    ok = val == "ログイン済み"
                    self.claude_btn.configure(text=f"{'✓' if ok else '!'} Claude：{val}" + ("" if ok else "（押してログイン）"))
                elif kind == "done":
                    self.busy(False)
                    if val:
                        self.last_link = val
                        self.open_btn.configure(state="normal")
                        self.state_text.set("完了しました")
                        webbrowser.open(val)
                elif kind == "error":
                    self.state_text.set("失敗しました")
                    messagebox.showerror("エラー", val)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def busy(self, on: bool):
        self.run_btn.configure(state="disabled" if on else "normal",
                               text="作成中…（数分かかります）" if on else "深掘り質問を作成  （Ctrl+Enter）")
        if on:
            self.progress.grid()
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.grid_remove()

    def login(self):
        def work():
            try:
                research.login(self.log)
            except Exception as e:
                self.q.put(("error", str(e)))
            self.q.put(("status", research.login_status()))
        threading.Thread(target=work, daemon=True).start()

    def update_gstatus(self):
        ok = bool(load_config().get("gas_url"))
        self.gas_btn.configure(text="✓ 出力先：設定済み" if ok else "! 出力先：未設定（押して設定）")

    def set_gas(self):
        cfg = load_config()
        url = simpledialog.askstring("Google出力先", "Apps Script のウェブアプリURLを貼り付けてください",
                                     initialvalue=cfg.get("gas_url", ""), parent=self.root)
        if not url:
            return
        url = url.strip()
        if not gas_ok(url):
            messagebox.showerror("エラー", "このURLに接続できませんでした。公開設定（アクセスできるユーザー: 全員）を確認してください。")
            return
        cfg["gas_url"] = url
        save_config(cfg)
        self.update_gstatus()
        self.log("Google出力先を設定しました。")

    def run(self):
        if str(self.run_btn.cget("state")) == "disabled":
            return
        name = self.name.get().strip()
        issues = self.issues.value()
        if not name or not issues:
            messagebox.showwarning("入力不足", "団体名と把握済みの課題を入力してください。\n"
                                   "課題が分からないときは「なし」と入れると、調査結果から推定します。")
            return
        try:
            minutes = max(15, min(180, int(self.minutes.get())))
        except ValueError:
            messagebox.showwarning("入力不足", "ヒアリング時間は数字（分）で入力してください。")
            return
        inp = {
            "name": name,
            "category": "" if self.category.get() == CATEGORY_CHOICES[0] else self.category.get(),
            "person": self.person.get().strip(),
            "minutes": minutes,
            "project": self.project.get().strip(),
            "issues": issues,
            "known": self.known.value(),
        }
        refresh = self.refresh.get()
        self.busy(True)

        def work():
            link = None
            try:
                link = run_pipeline(inp, refresh, log=self.log)
                self.log(f"完了: {link}")
            except Exception as e:
                self.log(f"失敗: {e}")
                (BASE / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
                self.q.put(("error", str(e)))
            self.q.put(("done", link))
        threading.Thread(target=work, daemon=True).start()


if __name__ == "__main__":
    set_app_id()
    root = Tk()
    App(root)
    root.mainloop()

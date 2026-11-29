"""Claude Code（月額プランのログイン）による団体調査。API は一切使わない。

出力の再現性のため:
  * Claude には「調べる」「決まった項目に書き写す」だけを任せる。
    判定・金額・質問の生成は analysis.py / questions.py のルールで行う。
  * 調査結果は団体名ごとにキャッシュし、2回目以降は同じ結果を使う。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import unicodedata
from datetime import date
from pathlib import Path

SCHEMA_VERSION = 2

CATEGORIES = ["行政機関", "公共・公益団体", "民間企業", "医療・福祉法人", "教育機関", "NPO・任意団体", "その他"]
BASE_LOCATIONS = [
    "函館市内に本拠",
    "道南（函館市外）に本拠",
    "道内他地域に本拠（函館に拠点あり）",
    "道外に本拠（函館に拠点あり）",
    "不明",
]
BASIS = ["公表値", "推定", "不明"]
WEB_PRESENCE = ["充実（予約・EC・会員等の機能あり）", "情報発信中心", "最低限・更新が古い", "確認できず"]

# API 課金に切り替わる原因になる環境変数は、Claude Code に渡さない
_API_ENV = ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_PROFILE",
            "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY"]


def _nullable(t: str) -> dict:
    return {"anyOf": [{"type": t}, {"type": "null"}]}


def _str_list() -> dict:
    return {"type": "array", "items": {"type": "string"}}


FACT_PROPS = {
    "official_name": {"type": "string"},
    "org_category": {"type": "string", "enum": CATEGORIES},
    "industry": {"type": "string"},
    "is_tourism_related": {"type": "boolean"},
    "address": _nullable("string"),
    "base_location": {"type": "string", "enum": BASE_LOCATIONS},
    "founded_year": _nullable("integer"),
    "employees": _nullable("integer"),
    "employees_basis": {"type": "string", "enum": BASIS},
    "revenue_million_yen": _nullable("number"),
    "revenue_basis": {"type": "string", "enum": BASIS},
    "capital_million_yen": _nullable("number"),
    "representative": _nullable("string"),
    "business_summary": {"type": "string"},
    "local_role": {"type": "string"},
    "local_relationships": _str_list(),
    "web_presence": {"type": "string", "enum": WEB_PRESENCE},
    "it_current_state": _str_list(),
    "recent_topics": _str_list(),
    "unknowns": _str_list(),
}

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "facts": {"type": "object", "properties": FACT_PROPS, "required": list(FACT_PROPS),
                  "additionalProperties": False},
        "sources": {"type": "array", "items": {
            "type": "object", "properties": {"title": {"type": "string"}, "url": {"type": "string"}},
            "required": ["title", "url"], "additionalProperties": False}},
    },
    "required": ["facts", "sources"],
    "additionalProperties": False,
}

SYSTEM = """あなたは函館のITシステム開発会社の営業調査担当です。
新規案件のヒアリング前に、相手団体の事実情報をWeb検索で集めます。
推測で埋めず、確認できた事実と出典を優先してください。数値は「公表値」か「推定（根拠付き）」かを必ず区別してください。"""

PROMPT = """次の団体について、WebSearch と WebFetch で調査してください。

団体名: {name}
{url_line}{category_line}
次の順番で確認してください。
1. 正式名称・法人格・所在地・設立年・代表者
2. 事業内容・業種（観光・宿泊・飲食など観光関連かどうか）
3. 規模: 従業員数（公式サイト、求人情報、業界団体名簿など）、売上高・事業収入・予算規模、資本金
   ※行政機関・公共団体は、職員数と該当部署の予算規模
4. 函館（道南）での立ち位置: 本拠地か支店か、地域での役割・知名度、行政・商工会議所・業界団体との関係、主要取引先
5. ITの現状: Webサイトの機能（予約・EC・会員）、使っていると分かるシステムやSaaS、DXの取り組み、IT人材の求人
6. 直近2〜3年の動き（新店舗、事業拡大、補助金採択、報道など）

結果は指定のJSON形式で返してください。ルール:
- 確認できなかった数値は null、文字列は null または空配列。推測で埋めない。
- employees / revenue_million_yen は数値のみ（revenue_million_yen は百万円単位）。範囲しか分からない場合は中央値を入れ、basis を「推定」にする。
- local_role は函館（道南）での役割・存在感を2〜3文で。
- 各リストは重要な順に最大6件、1件1文で簡潔に。
- unknowns にはヒアリングで確認すべき未確認事項を名詞句で入れる（例: 「正確な従業員数」「既存の会計ソフト」）。
- sources には実際に参照したページを重要な順に最大10件。"""


# ---------------------------------------------------------------- claude code

def find_claude() -> Path | None:
    """Claude Code を探す。単体版・Claude Desktop 付属・VS Code 拡張付属のうち一番新しいもの（Windows / Mac）。"""
    import shutil
    home = Path.home()
    win = os.name == "nt"
    exe = "claude.exe" if win else "claude"
    cands = [p for p in [home / ".local" / "bin" / exe, home / ".claude" / "local" / exe,
                         Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")] if p.exists()]
    if win:
        appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
        cands += list((appdata / "Claude" / "claude-code").glob("*/*/claude.exe"))
    else:
        cands += list((home / "Library" / "Application Support" / "Claude" / "claude-code").glob("*/*/claude"))
    cands += list((home / ".vscode" / "extensions").glob(f"anthropic.claude-code-*/resources/native-binary/{exe}"))
    found_on_path = shutil.which("claude")
    if found_on_path:
        cands.append(Path(found_on_path))
    if not cands:
        return None

    def ver(p):
        found = re.findall(r"(\d+)\.(\d+)\.(\d+)", str(p))
        return tuple(int(x) for x in found[-1]) if found else (0,)
    return max(cands, key=ver)


def _env() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in _API_ENV}
    env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    return env


def _run(args: list[str], **kw) -> subprocess.CompletedProcess:
    exe = find_claude()
    if not exe:
        raise RuntimeError("Claude Code が見つかりません。「Claudeにログイン」を押してください。")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    return subprocess.run([str(exe), *args], env=_env(), capture_output=True, creationflags=flags, **kw)


def _auth() -> dict:
    out = _run(["auth", "status", "--json"], timeout=30)
    try:
        return json.loads(out.stdout.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return {}


def login_status() -> str:
    if not find_claude():
        return "未ログイン"
    try:
        a = _auth()
    except Exception:
        return "状態不明"
    if not a.get("loggedIn"):
        return "未ログイン"
    if a.get("authMethod") != "claude.ai":
        return "要再ログイン（API課金のログイン）"
    return "ログイン済み"


def install_claude_code(log) -> None:
    """公式インストーラで Claude Code を入れる。"""
    log("Claude Code をインストール中…（初回のみ）")
    if os.name == "nt":
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
               "irm https://claude.ai/install.ps1 | iex"]
    else:
        cmd = ["bash", "-c", "curl -fsSL https://claude.ai/install.sh | bash"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if not find_claude():
        raise RuntimeError("Claude Code のインストールに失敗しました。\n" + (r.stderr or r.stdout)[-500:])


def login(log=print) -> None:
    if not find_claude():
        install_claude_code(log)
    a = _auth()
    if a.get("loggedIn") and a.get("authMethod") != "claude.ai":
        _run(["auth", "logout"], timeout=60)
    log("ブラウザで Claude にログインしてください…")
    exe = find_claude()
    subprocess.run([str(exe), "auth", "login", "--claudeai"], env=_env(), check=True)


# ---------------------------------------------------------------- cache

def cache_key(name: str) -> str:
    s = unicodedata.normalize("NFKC", name).lower()
    s = re.sub(r"[\s・･,，.。()（）「」『』\-ー_]", "", s)
    for w in ["株式会社", "有限会社", "合同会社", "一般社団法人", "公益社団法人", "一般財団法人",
              "公益財団法人", "社会福祉法人", "医療法人社団", "医療法人", "特定非営利活動法人", "npo法人", "(株)", "(有)"]:
        s = s.replace(w, "")
    s = re.sub(r'[\\/:*?"<>|]', "", s)
    return s or "unnamed"


def _cache_file(cache_dir: Path, name: str) -> Path:
    return cache_dir / f"{cache_key(name)}.json"


def load_cache(cache_dir: Path, name: str) -> dict | None:
    f = _cache_file(cache_dir, name)
    if not f.exists():
        return None
    data = json.loads(f.read_text(encoding="utf-8"))
    return data if data.get("schema_version") == SCHEMA_VERSION else None


def save_cache(cache_dir: Path, name: str, record: dict) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    _cache_file(cache_dir, name).write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- investigate

def _research(name: str, url: str, category: str, model: str) -> dict:
    prompt = PROMPT.format(
        name=name,
        url_line=f"公式サイト: {url}\n" if url else "",
        category_line=f"種別（入力者の認識）: {category}\n" if category else "",
    )
    data = claude_json(prompt, OUTPUT_SCHEMA, SYSTEM, model, tools="WebSearch,WebFetch")
    if "facts" not in data:
        raise RuntimeError("調査結果を読み取れませんでした。もう一度実行してください。")
    return data


def claude_json(prompt: str, schema: dict, system: str, model: str, tools: str = "",
                effort: str = "high", timeout: int = 1200) -> dict:
    """Claude Code を1回動かし、schema に沿った JSON を返す。"""
    if login_status() != "ログイン済み":
        raise RuntimeError("Claude にログインしていません。「Claudeにログイン」を押してください。")
    args = ["-p", "--output-format", "json", "--no-session-persistence",
            "--tools", tools, "--setting-sources", "project",
            "--model", model, "--effort", effort,
            "--append-system-prompt", system,
            "--json-schema", json.dumps(schema, ensure_ascii=False)]
    if tools:
        args += ["--allowedTools", tools]
    with tempfile.TemporaryDirectory() as work:  # 空のフォルダで動かし、周りの設定を読ませない
        out = _run(args, input=prompt.encode("utf-8"), timeout=timeout, cwd=work)
    text = out.stdout.decode("utf-8", "replace")
    try:
        res = json.loads(text)
    except json.JSONDecodeError:
        err = out.stderr.decode("utf-8", "replace") or text
        raise RuntimeError(f"Claude Code の実行に失敗しました: {err[-500:]}")
    if res.get("is_error") or res.get("subtype") != "success":
        msg = str(res.get("result") or res.get("subtype"))
        if "limit" in msg.lower():
            msg = "Claude の利用上限に達しました。時間をおいて再実行してください。\n" + msg
        raise RuntimeError(f"Claude Code エラー: {msg[-500:]}")
    data = res.get("structured_output")
    if not isinstance(data, dict):
        raise RuntimeError("Claude の出力を読み取れませんでした。もう一度実行してください。")
    return data


def investigate(name: str, url: str, category: str, model: str, cache_dir: Path,
                refresh: bool, log) -> dict:
    """{'facts', 'sources', 'researched_on', 'from_cache'} を返す。"""
    if not refresh:
        cached = load_cache(cache_dir, name)
        if cached:
            log(f"保存済みの調査結果を使用（調査日 {cached['researched_on']}）")
            cached["from_cache"] = True
            return cached

    log("Claude で調査中（数分かかります）…")
    data = _research(name, url, category, model)
    record = {
        "schema_version": SCHEMA_VERSION,
        "input_name": name,
        "input_url": url,
        "researched_on": date.today().isoformat(),
        "facts": data["facts"],
        "sources": data.get("sources") or [],
    }
    save_cache(cache_dir, name, record)
    record["from_cache"] = False
    return record

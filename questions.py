"""課題が分かっている前提で、それを深掘りする質問を作る。

* 観点（枠）と質問の数はルールで決める。中身は Claude が案件に合わせて書く。
* ヒアリング時間から「必須」の数を決め、時間内に聞き切れる量にする。
* 同じ入力なら保存した結果を使うので、誰がいつ実行しても同じ質問になる。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from assist_hearing import research
from assist_hearing.analysis import fmt_range

VIEWPOINTS = [
    "実例",          # 課題が実際に起きた直近の出来事
    "頻度・量",      # 月何回・1回何時間・何人
    "損失の金額",    # 時間×人×時給、取りこぼし、廃棄など年間の円
    "原因・回避策",  # なぜ起きるか、今どう凌いでいるか
    "当事者",        # 誰が困り、誰が使い、誰が入力するか
    "成功の物差し",  # 導入後にどの数字がどう変われば成功か
    "決め方・お金",  # 決裁者、予算の上限、時期
    "制約",          # やってほしくないこと、使える時間・機器の前提
]
MIN_PER_QUESTION = 5  # 深掘りの追加質問を含めた1問あたりの目安（分）
EXTRA = 3             # 時間が余ったとき用

SYSTEM = """あなたは函館のITシステム開発会社で、受注前ヒアリングの設計を担当しています。
目的は、限られた時間で「提案と見積もりを決めるのに必要なこと」だけを聞き出すことです。
一般論の質問や、調べれば分かる質問は作りません。"""

RULES = """質問を作るときのルール:
1. すでに分かっていること（調査結果・入力メモ）は聞かない。前提がずれていると致命的なものだけ「〜と伺っていますが、今もそうですか」と確認する。
2. 主語を必ず書く（例:「社長ご自身が」「パートさんが」「農場の管理者が」）。相手の立場（現場に出ているか等）に合わせる。
3. 数字で答えられる聞き方にする（月に何回、1回何分、何人で、年間いくら）。工数は相手個人ではなく組織全体・年間で聞く。
4. 損失は金額にできる聞き方にする（「そのとき何が起き、いくら損したか」「その作業に誰が何時間かけているか」）。
5. 1問1論点。専門用語・IT用語を使わない。
6. 機種・型番・電波・アプリ名など、導入が決まってから確認すればよい技術的な細部は質問にせず later_check に入れる。
7. 順番は重要度順。最初の数問だけで「損失の金額」「成功の物差し」「決め方・お金」が分かるようにする。
8. hypothesis は調査結果と入力から言える具体的な見立て。aim は「この答えで提案・見積もりの何が決まるか」。follow_up は答えが返ってきた直後に掘り下げる一言。"""

PROMPT = """次の案件のヒアリングで聞く質問を、ちょうど {total} 問作ってください。

# 相手
団体名: {name}
話を聞く相手: {person}
ヒアリング時間: {minutes}分（最初の {must} 問は必ず聞く。残りは時間が余ったら）

# 想定案件
{project}

# 把握済みの課題
{issues}

# 分かっていること・前回のメモ
{known}

# 調査で分かったこと
{facts}

# 支払い可能額の目安（社内推計）
初期費用 {initial}、月額保守 {monthly}

# 観点
質問は次の観点から選ぶ（同じ観点を複数回使ってよい）: {viewpoints}

{rules}

あわせて次も返してください。
- goals: このヒアリングで必ず持ち帰ること（3件。数字や決定事項の形で）
- premises: 相手について事前に押さえておく前提（最大4件）
- do_not_ask: 把握済みなので聞かなくてよいこと（item: 内容、known: 分かっている答え）
- later_check: 導入が決まってから確認すればよい技術的な事項"""


def _schema(total: int) -> dict:
    q = {
        "type": "object",
        "properties": {
            "viewpoint": {"type": "string", "enum": VIEWPOINTS},
            "issue": {"type": "string"},
            "question": {"type": "string"},
            "aim": {"type": "string"},
            "hypothesis": {"type": "string"},
            "follow_up": {"type": "string"},
        },
        "required": ["viewpoint", "issue", "question", "aim", "hypothesis", "follow_up"],
        "additionalProperties": False,
    }
    strs = {"type": "array", "items": {"type": "string"}}
    return {
        "type": "object",
        "properties": {
            "goals": strs,
            "premises": strs,
            "questions": {"type": "array", "items": q, "minItems": total, "maxItems": total},
            "do_not_ask": {"type": "array", "items": {
                "type": "object", "properties": {"item": {"type": "string"}, "known": {"type": "string"}},
                "required": ["item", "known"], "additionalProperties": False}},
            "later_check": strs,
        },
        "required": ["goals", "premises", "questions", "do_not_ask", "later_check"],
        "additionalProperties": False,
    }


NO_ISSUES = {"", "なし", "無し", "特になし", "とくになし", "不明", "ない", "未定", "-", "ー", "なし。"}
GUESS_NOTE = ("（把握済みの課題はありません。調査結果と案件から、この団体にありそうな課題を2〜3個推定してください。"
              "推定した課題を対象にする質問は、issue の先頭に必ず「【推定】」と付けてください。"
              "最初の2問は、推定した課題が本当にあるか・どれが一番困っているかを確かめる質問（観点「実例」）にしてください。）")


def is_unknown(issues: str) -> bool:
    return issues.strip().replace(" ", "").replace("　", "") in NO_ISSUES


def counts(minutes: int) -> tuple[int, int]:
    must = max(3, min(12, minutes // MIN_PER_QUESTION))
    return must, must + EXTRA


def build_plan(inp: dict, record: dict, analysis: dict, model: str, cache_dir: Path, refresh: bool, log) -> dict:
    """inp: name, person, minutes, project, issues, known。"""
    must, total = counts(inp["minutes"])
    key_src = json.dumps({"inp": inp, "researched_on": record["researched_on"], "model": model, "v": 1},
                         ensure_ascii=False, sort_keys=True)
    f = cache_dir / "plans" / (hashlib.sha256(key_src.encode("utf-8")).hexdigest()[:16] + ".json")
    if f.exists() and not refresh:
        log("保存済みの質問を使用")
        return json.loads(f.read_text(encoding="utf-8"))

    b = analysis["budget"]
    prompt = PROMPT.format(
        total=total, must=must, name=inp["name"], person=inp["person"] or "（未入力）",
        minutes=inp["minutes"], project=inp["project"] or "（未入力）",
        issues=GUESS_NOTE if is_unknown(inp["issues"]) else inp["issues"],
        known=inp["known"] or "（なし）",
        facts=json.dumps(record["facts"], ensure_ascii=False, indent=1),
        initial=fmt_range(b["initial"]), monthly=fmt_range(b["monthly"]),
        viewpoints="、".join(VIEWPOINTS), rules=RULES,
    )
    log("Claude で深掘り質問を作成中…")
    plan = research.claude_json(prompt, _schema(total), SYSTEM, model, effort="high", timeout=900)
    qs = plan.get("questions") or []
    if len(qs) < must:
        raise RuntimeError("質問の作成に失敗しました。もう一度実行してください。")
    plan["questions"] = qs[:total]
    for i, q in enumerate(plan["questions"]):
        q["priority"] = "必須" if i < must else "時間があれば"
    plan["must"] = must
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return plan

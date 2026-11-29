"""Google スプレッドシートの中身（シートごとの行と書式の指定）を作る。Apps Script 側で組み立てる。"""
from __future__ import annotations

from assist_hearing.analysis import fmt_million, fmt_range


def _num(v, unit, basis):
    return "不明" if v is None else f"{v:,}{unit}（{basis}）"


class _Sheet:
    def __init__(self, name: str, widths: list[int]):
        self.spec = {"name": name, "widths": widths, "rows": [], "sections": [], "header": [], "keyRows": [],
                     "notes": [], "links": []}
        self.n = len(widths)

    def row(self, *cells) -> int:
        cells = [("" if c is None else str(c)) for c in cells]
        self.spec["rows"].append(cells + [""] * (self.n - len(cells)))
        return len(self.spec["rows"]) - 1

    def title(self, text):
        self.spec["titleRow"] = self.row(text)

    def note(self, text):
        self.spec["notes"].append(self.row(text))

    def section(self, text):
        self.spec["sections"].append(self.row(text))

    def header(self, *cells):
        self.spec["header"].append(self.row(*cells))

    def kv(self, key, value):
        self.spec["keyRows"].append(self.row(key, value))

    def items(self, key, items):
        items = list(items or [])
        if not items:
            self.kv(key, "（なし）")
        for i, t in enumerate(items):
            self.kv(key if i == 0 else "", f"・{t}")


def _hearing_sheet(inp: dict, plan: dict, org: str) -> dict:
    h = _Sheet("深掘りヒアリング", [36, 80, 90, 120, 260, 200, 220, 220, 240, 44])
    h.title(f"深掘りヒアリング：{org}")
    h.note(f"相手：{inp['person'] or '（未入力）'}　／　時間：{inp['minutes']}分（必須 {plan['must']}問）　／　"
           f"案件：{inp['project'] or '（未入力）'}")

    if inp.get("guessed"):
        h.note("※ 把握済みの課題が「なし」のため、課題は調査結果からの推定です（【推定】の付いた質問）。最初の質問で本当にあるかを確かめてください。")
    h.section("このヒアリングで持ち帰ること")
    h.items("目的", plan.get("goals"))
    h.items("相手の前提", plan.get("premises"))

    h.section("質問（上から順に。必須だけで時間を使い切ってよい）")
    h.header("No", "優先", "観点", "対象の課題", "質問", "狙い（これで何が決まるか）", "仮説", "答えが出たら次に聞く",
             "回答メモ", "確認")
    first = len(h.spec["rows"])
    for i, q in enumerate(plan["questions"], start=1):
        h.row(i, q["priority"], q["viewpoint"], q["issue"], q["question"], q["aim"], q["hypothesis"],
              q["follow_up"], "", "")
    last = len(h.spec["rows"])
    h.spec.update(checkboxCol=9, checkboxRows=list(range(first, last)))

    h.section("聞かなくてよいこと（把握済み）")
    dna = plan.get("do_not_ask") or []
    if not dna:
        h.kv("", "（なし）")
    for x in dna:
        h.kv(x["item"], x["known"])
    h.section("導入が決まってから確認すること")
    h.items("", plan.get("later_check"))
    return h.spec


def _overview_sheet(inp: dict, record: dict, a: dict, org: str) -> dict:
    f = record["facts"]
    s, p, b = a["scale"], a["position"], a["budget"]
    o = _Sheet("団体概要", [170, 760])
    o.title(f"団体概要：{org}")
    o.note(f"調査日 {record['researched_on']}")

    o.section("入力した内容")
    o.kv("想定案件", inp["project"] or "（未入力）")
    o.kv("把握済みの課題", inp["issues"])
    o.kv("分かっていること", inp["known"] or "（なし）")

    o.section("1. 基本情報")
    o.kv("正式名称", org)
    o.kv("種別／業種", f"{f.get('org_category')}／{f.get('industry')}")
    o.kv("所在地", f.get("address") or "不明")
    o.kv("設立", f"{f['founded_year']}年" if f.get("founded_year") else "不明")
    o.kv("代表者", f.get("representative") or "不明")
    o.kv("従業員・職員数", _num(f.get("employees"), "人", f.get("employees_basis")))
    o.kv("売上・予算規模", f"{fmt_million(f.get('revenue_million_yen'))}（{f.get('revenue_basis')}）"
         if f.get("revenue_million_yen") is not None else "不明")
    o.kv("事業内容", f.get("business_summary") or "")

    o.section("2. 規模・函館での立ち位置")
    o.kv("規模", f"{s['label']}　（根拠：{s['basis']}）")
    o.kv("立ち位置", f"{p['label']}　（{'・'.join(p['tags'])}）")
    o.kv("地域での役割", f.get("local_role") or "")
    o.items("地域の関係先", f.get("local_relationships"))

    o.section("3. 支払い可能額の目安")
    o.kv("初期費用", fmt_range(b["initial"]))
    o.kv("月額保守", fmt_range(b["monthly"]))
    if b["annual_it"]:
        o.kv("年間IT支出（推計）", fmt_range(b["annual_it"]))
    if b["public"]:
        o.kv("調達上の注意", "公共調達のため、金額により随意契約／見積合わせ／入札が分かれる。上限額と予算時期を要確認。")
    o.kv("算出方法", "／".join(b["notes"]))

    o.section("4. ITの現状")
    o.kv("Webサイト", f.get("web_presence", ""))
    o.items("確認できたこと", f.get("it_current_state"))

    o.section("5. 最近の動き")
    o.items("", f.get("recent_topics"))

    o.section("6. 出典")
    srcs = [x for x in (record.get("sources") or []) if x.get("url")]
    if not srcs:
        o.kv("", "（出典なし）")
    for i, x in enumerate(srcs, start=1):
        r = len(o.spec["rows"])
        o.kv(str(i), x.get("title") or x["url"])
        o.spec["links"].append({"r": r, "c": 1, "url": x["url"]})
    return o.spec


def build_sheets(inp: dict, record: dict, a: dict, plan: dict) -> list[dict]:
    org = record["facts"].get("official_name") or inp["name"]
    return [_hearing_sheet(inp, plan, org), _overview_sheet(inp, record, a, org)]

"""調査事実 → 規模・函館での立ち位置・支払い可能額。すべて固定ルールで算出する。"""
from __future__ import annotations

PUBLIC = {"行政機関", "公共・公益団体"}


def _band(value, table):
    for limit, label in table:
        if value <= limit:
            return label
    return table[-1][1]


def judge_scale(f: dict, rules: dict) -> dict:
    emp, rev = f.get("employees"), f.get("revenue_million_yen")
    if emp is not None:
        label = _band(emp, rules["scale_by_employees"])
        basis = f"従業員・職員数 {emp:,}人（{f.get('employees_basis', '不明')}）"
    elif rev is not None:
        label = _band(rev, rules["scale_by_revenue_million_yen"])
        basis = f"売上・予算規模 {fmt_million(rev)}（{f.get('revenue_basis', '不明')}）"
    else:
        label, basis = "不明", "従業員数・売上ともに確認できず"
    order = ["零細", "小規模", "中小", "中堅", "大規模"]
    return {"label": label, "rank": order.index(label) if label in order else -1, "basis": basis}


def judge_position(f: dict, scale: dict, this_year: int) -> dict:
    loc = f.get("base_location", "不明")
    founded = f.get("founded_year")
    age = this_year - founded if founded else None
    local = loc in ("函館市内に本拠", "道南（函館市外）に本拠")

    if f.get("org_category") in PUBLIC:
        label = "行政・公共セクター"
    elif not local and loc != "不明":
        label = "域外本拠の組織（函館は拠点の一つ）"
    elif local and scale["rank"] >= 3:
        label = "地域の中核組織"
    elif local and age is not None and age >= 50:
        label = "地元の老舗"
    elif local and age is not None and age < 10:
        label = "地元の新興・成長期組織"
    elif local:
        label = "地元の中小組織"
    else:
        label = "判定不能（所在地未確認）"

    tags = []
    if age is not None:
        tags.append(f"設立{age}年")
    if f.get("is_tourism_related"):
        tags.append("観光関連")
    tags.append(loc)
    return {"label": label, "age": age, "is_local": local, "tags": tags}


def estimate_budget(f: dict, scale: dict, rules: dict) -> dict:
    lo, hi = rules["initial_cost_man_yen"][scale["label"]]
    mult = rules["category_multiplier"].get(f.get("org_category"), 0.8)
    lo, hi = lo * mult, hi * mult
    notes = [f"規模「{scale['label']}」の標準レンジ × 種別係数 {mult}"]

    rev = f.get("revenue_million_yen")
    it_lo = it_hi = None
    if rev is not None and f.get("org_category") not in PUBLIC:
        r_lo, r_hi = rules["it_spend_ratio_of_revenue"]
        it_lo, it_hi = rev * 100 * r_lo, rev * 100 * r_hi  # 百万円 → 万円
        cap = it_hi * rules["project_cap_years_of_it_spend"]
        if cap < hi:
            hi = max(cap, 10)
            notes.append(f"売上から見た年間IT支出（{r_lo:.1%}〜{r_hi:.1%}）の"
                         f"{rules['project_cap_years_of_it_spend']}年分で上限を補正")
        lo = min(lo, hi)

    m = rules["maintenance_ratio_per_year"]
    return {
        "initial": (round_man(lo), round_man(hi)),
        "monthly": (round_man(lo * m / 12, 1), round_man(hi * m / 12, 1)),
        "annual_it": (round_man(it_lo), round_man(it_hi)) if it_lo is not None else None,
        "notes": notes + [f"月額保守は初期費用の年{m:.0%}を12で割った値"],
        "public": f.get("org_category") in PUBLIC,
    }


def round_man(v, step=10):
    if v is None:
        return None
    if v < step:
        return max(1, int(round(v)))
    return int(round(v / step) * step)


def fmt_million(v) -> str:
    if v is None:
        return "不明"
    if v >= 100:
        return f"約{v / 100:,.1f}億円"
    return f"約{v:,.0f}百万円"


def fmt_range(r) -> str:
    return f"{r[0]:,}〜{r[1]:,}万円"


def analyze(f: dict, rules: dict, this_year: int) -> dict:
    scale = judge_scale(f, rules)
    return {
        "scale": scale,
        "position": judge_position(f, scale, this_year),
        "budget": estimate_budget(f, scale, rules),
    }

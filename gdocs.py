"""Google Apps Script のウェブアプリに送って Google スプレッドシートを作る。Google のログインは不要。"""
from __future__ import annotations

import json
import urllib.error
import urllib.request


def _post(url: str, payload: dict, timeout: int = 180) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # Apps Script の転送(302)は自動で追う
            body = r.read().decode("utf-8", "replace")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Googleスプレッドシートの作成先に接続できません: {e}")
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        raise RuntimeError("作成先の応答が不正です。Apps Script の公開設定（アクセスできるユーザー: 全員）を確認してください。")


def create_sheet(title: str, sheets: list[dict], gas_url: str, secret: str) -> str:
    if not gas_url:
        raise RuntimeError("Google出力先が未設定です。「Google出力先を設定」から設定してください。")
    res = _post(gas_url, {"secret": secret, "title": title, "sheets": sheets})
    if not res.get("ok"):
        raise RuntimeError(f"Googleスプレッドシートの作成に失敗しました: {res.get('error')}")
    if "/spreadsheets/" not in res.get("url", ""):
        raise RuntimeError("Apps Script が古い版のままです。Code.gs を貼り直し、「デプロイを管理」から新バージョンでデプロイしてください。")
    return res["url"]

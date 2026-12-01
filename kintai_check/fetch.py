#!/usr/bin/env python3
"""OBPM Neo / 申請システムから CSV を取得する（手元PCで実行）

SSO ログインは開いたブラウザで本人が行い、その後の画面操作と CSV 出力を自動化する。
ログイン状態は .browser_profile に保存されるので、次回以降はログイン不要なことが多い。

使い方:
    python fetch.py 2026-11              # 取得のみ → input/2026-11/
    python fetch.py 2026-11 --check      # 取得してそのままチェック実行
    python fetch.py 2026-11 --only attendance workload   # 一部だけ再取得
    python fetch.py --record https://pkan.sint.co.jp/    # 操作を記録してセレクタを調べる
"""
from __future__ import annotations

import argparse
import calendar
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import yaml

BASE = Path(__file__).resolve().parent


def placeholders(month: str) -> dict:
    y, m = map(int, month.split("-"))
    last = calendar.monthrange(y, m)[1]
    return {
        "yyyy": f"{y}", "m": f"{m}", "mm": f"{m:02d}", "yyyymm": f"{y}{m:02d}",
        "first": f"{y}/{m:02d}/01", "last": f"{y}/{m:02d}/{last:02d}",
        "first_iso": f"{y}-{m:02d}-01", "last_iso": f"{y}-{m:02d}-{last:02d}",
    }


def fmt(v, ph):
    return str(v).format(**ph) if isinstance(v, (str, int)) else v


def has_todo(src: dict) -> bool:
    return "TODO" in json.dumps(src, ensure_ascii=False)


def run_steps(page, steps, ph):
    for st in steps:
        (op, arg), = st.items()
        if op == "goto":
            page.goto(fmt(arg, ph))
            page.wait_for_load_state("networkidle")
        elif op == "click":
            page.locator(fmt(arg, ph)).first.click()
            page.wait_for_load_state("networkidle")
        elif op == "fill":
            page.locator(fmt(arg["selector"], ph)).first.fill(fmt(arg["value"], ph))
        elif op == "select":
            page.locator(fmt(arg["selector"], ph)).first.select_option(fmt(arg["value"], ph))
        elif op == "check":
            page.locator(fmt(arg, ph)).first.check()
        elif op == "wait":
            page.wait_for_timeout(int(arg))
        elif op == "wait_for":
            page.locator(fmt(arg, ph)).first.wait_for()
        else:
            raise ValueError(f"未対応の操作: {op}")


def is_logged_in(page, cfg: dict) -> bool:
    """ログイン済み判定: 対象サイトのURLにいて、パスワード入力欄がなく、(設定があれば) 指定要素が見えている"""
    from urllib.parse import urlparse
    if urlparse(page.url).hostname != urlparse(cfg["login_url"]).hostname:
        return False  # SSO（Microsoft 等）のログイン画面にリダイレクトされている
    if page.locator("input[type=password]").count() > 0:
        return False
    sel = cfg.get("logged_in_selector")
    return not sel or "TODO" in sel or page.locator(sel).count() > 0


def wait_login(page, cfg: dict, auto: bool):
    page.goto(cfg["login_url"])
    if not auto:
        print("\n>>> 開いたブラウザで SSO ログインを完了し、トップ画面が表示されたら Enter を押してください")
        print("    （すでにログイン済みならそのまま Enter）")
        input()
        return
    # 無人実行: ログイン済みならすぐ進む。切れていればブラウザを開いたまま待つ
    limit = int(cfg.get("login_wait_minutes", 30)) * 60
    for i in range(limit // 2):
        page.wait_for_timeout(2000)
        if is_logged_in(page, cfg):
            print("ログイン済みを確認しました")
            return
        if i == 0:
            print(f">>> SSO ログインが必要です。開いたブラウザでログインしてください（最大 {limit // 60} 分待ちます）")
    raise SystemExit("ログインが確認できなかったため中止しました（次回手動で実行してください）")


def fetch(month: str, cfg: dict, only: list[str] | None, headless: bool, auto: bool = False) -> Path:
    from playwright.sync_api import sync_playwright

    ph = placeholders(month)
    out = BASE / "input" / month
    shots = out / "_screenshots"
    shots.mkdir(parents=True, exist_ok=True)
    log = []

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(BASE / cfg.get("profile_dir", ".browser_profile")),
            channel=cfg.get("browser_channel") or None,
            headless=headless, accept_downloads=True, viewport={"width": 1600, "height": 1000},
        )
        ctx.set_default_timeout(cfg.get("timeout_ms", 30000))
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        wait_login(page, cfg, auto)

        for key, src in cfg["sources"].items():
            if only and key not in only:
                continue
            title = src.get("title", key)
            if has_todo(src):
                print(f"[スキップ] {title}: fetch_config.yaml に TODO が残っています")
                log.append({"source": key, "status": "skipped(TODO)"})
                continue
            try:
                run_steps(page, src.get("steps", []), ph)
                stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                shot = shots / f"{key}_{stamp}.png"
                page.screenshot(path=str(shot), full_page=True)  # エビデンス: 出力直前の画面
                with page.expect_download() as dl:
                    page.locator(fmt(src["download"], ph)).first.click()
                dest = out / src["save_as"]
                dl.value.save_as(str(dest))
                print(f"[取得] {title} → {dest.relative_to(BASE)}  ({dest.stat().st_size:,} bytes)")
                log.append({"source": key, "status": "ok", "file": src["save_as"],
                            "original_name": dl.value.suggested_filename, "url": page.url,
                            "screenshot": str(shot.relative_to(out)), "fetched_at": stamp})
            except Exception as e:  # 1画面の失敗で全体を止めない
                shot = shots / f"{key}_ERROR.png"
                page.screenshot(path=str(shot), full_page=True)
                print(f"[失敗] {title}: {e.__class__.__name__}: {str(e).splitlines()[0]}  画面: {shot.name}")
                log.append({"source": key, "status": "error", "error": str(e), "url": page.url})
        ctx.close()

    (out / "_fetch_log.json").write_text(json.dumps(
        {"month": month, "fetched_at": dt.datetime.now().isoformat(timespec="seconds"), "results": log},
        ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def record(url: str, cfg: dict):
    """playwright codegen をログイン状態付きで起動。操作するとセレクタ付きのコードが表示される"""
    cmd = [sys.executable, "-m", "playwright", "codegen", "--target", "python",
           "--user-data-dir", str(BASE / cfg.get("profile_dir", ".browser_profile")), url]
    if cfg.get("browser_channel"):
        cmd[4:4] = ["--channel", cfg["browser_channel"]]
    print("記録用ブラウザを開きます。検索条件の入力 → 検索 → CSV出力 まで操作し、")
    print("右側の Playwright Inspector に出たコードをコピーしてください（パスワード入力部分は除く）。")
    subprocess.run(cmd)


def main():
    ap = argparse.ArgumentParser(description="OBPM Neo / 申請システムから CSV を取得")
    ap.add_argument("month", nargs="?", help="対象月 YYYY-MM（省略時は先月）")
    ap.add_argument("--check", action="store_true", help="取得後に check.py を実行")
    ap.add_argument("--only", nargs="+", help="取得する対象（attendance workload completion leave_requests holiday_work_requests）")
    ap.add_argument("--auto", action="store_true", help="無人実行（Enter 待ちせず、ログイン済みを自動判定）")
    ap.add_argument("--headless", action="store_true", help="ブラウザを表示しない（ログイン済みの場合のみ）")
    ap.add_argument("--record", metavar="URL", help="操作を記録してセレクタを調べる")
    ap.add_argument("--config", default=str(BASE / "fetch_config.yaml"))
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    if args.record:
        record(args.record, cfg)
        return
    month = args.month or (dt.date.today().replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
    out = fetch(month, cfg, args.only, args.headless, args.auto)
    print(f"保存先: {out}")
    if args.check:
        subprocess.run([sys.executable, str(BASE / "check.py"), month], check=False)


if __name__ == "__main__":
    main()

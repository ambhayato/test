#!/usr/bin/env python3
"""月次勤怠チェックツール

OBPM Neo からエクスポートした勤怠・工数・休暇申請・休日出勤申請・完了チェック状況の CSV を
メンバー一覧（members.csv）と突き合わせ、チェック結果とエビデンスを出力する。

使い方:
    python check.py 2026-11                       # input/2026-11/ を読む
    python check.py 2026-11 --input sample_input/2026-11
"""
from __future__ import annotations

import argparse
import calendar
import datetime as dt
import getpass
import hashlib
import json
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import yaml

BASE = Path(__file__).resolve().parent

CHECKS = [
    ("C1", "勤怠入力"),
    ("C2", "在宅勤務日数"),
    ("C3", "工数入力"),
    ("C4", "完了チェック"),
    ("C5", "勤怠と工数の差異"),
    ("C6", "有給と申請の一致"),
    ("C7", "休暇の工数"),
    ("C8", "休日出勤申請"),
]


@dataclass
class Finding:
    emp_id: str
    name: str
    check_id: str
    date: str          # 該当日（月全体の指摘は空）
    message: str       # メンバーに伝える指摘文
    evidence: str      # 判定根拠（データ値）


@dataclass
class Evidence:
    """チェックごとの判定根拠（OKの場合も残す）"""
    rows: dict[str, list[dict]] = field(default_factory=lambda: {c: [] for c, _ in CHECKS})

    def add(self, check_id: str, **row):
        self.rows[check_id].append(row)


# ------------------------------------------------------------------ utilities
def to_hours(v) -> float:
    """'7:30' / '7.5' / 7.5 / 空 → 時間(float)"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return 0.0
    s = str(v).strip()
    if s == "" or s.lower() == "nan":
        return 0.0
    if ":" in s:
        h, m = s.split(":")[:2]
        sign = -1 if h.startswith("-") else 1
        return sign * (abs(int(h)) + int(m) / 60)
    return float(s)


def to_date(v) -> dt.date | None:
    if v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() == "":
        return None
    return pd.to_datetime(str(v).strip().replace("/", "-")).date()


def blank(v) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() in ("", "nan")


def fmt_h(h: float) -> str:
    m = round(h * 60)
    return f"{m // 60}:{m % 60:02d}" if m >= 0 else f"-{(-m) // 60}:{(-m) % 60:02d}"


def load_csv(path: Path, colmap: dict, encoding: str, required: bool = True) -> pd.DataFrame:
    if not path.exists():
        if required:
            raise FileNotFoundError(f"入力ファイルがありません: {path}")
        return pd.DataFrame(columns=list(colmap))
    try:
        df = pd.read_csv(path, dtype=str, encoding=encoding, keep_default_na=False)
    except UnicodeDecodeError:  # OBPM Neo 等の CSV は Shift_JIS の場合がある
        df = pd.read_csv(path, dtype=str, encoding="cp932", keep_default_na=False)
    df.columns = [c.strip() for c in df.columns]
    missing = [v for v in colmap.values() if v not in df.columns]
    if missing:
        raise ValueError(f"{path.name} に列がありません: {missing}（config.yaml の columns を確認）")
    df = df.rename(columns={v: k for k, v in colmap.items()})[list(colmap)]
    df["emp_id"] = df["emp_id"].str.strip()
    if "date" in df.columns:
        df["date"] = df["date"].map(to_date)
    return df


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ------------------------------------------------------------------ calendar
def business_days(year: int, month: int, cal: dict) -> tuple[list[dt.date], set[dt.date]]:
    extra_h = {to_date(d) for d in cal.get("extra_holidays", [])}
    extra_w = {to_date(d) for d in cal.get("extra_workdays", [])}
    jp = None
    if cal.get("use_jp_public_holidays", True):
        try:
            import jpholiday as jp  # noqa: F401
        except ImportError:
            print("警告: jpholiday が未インストールのため祝日を考慮しません（pip install jpholiday）", file=sys.stderr)
    days, holidays = [], set()
    for d in range(1, calendar.monthrange(year, month)[1] + 1):
        day = dt.date(year, month, d)
        off = day.weekday() >= 5 or (jp is not None and jp.is_holiday(day)) or day in extra_h
        if day in extra_w:
            off = False
        (holidays.add(day) if off else days.append(day))
    return days, holidays


# ------------------------------------------------------------------ checks
def run_checks(month: str, input_dir: Path, cfg: dict):
    year, mon = map(int, month.split("-"))
    enc = cfg.get("encoding", "utf-8-sig")
    cols, files, rules = cfg["columns"], cfg["files"], cfg["rules"]

    members = pd.read_csv(BASE / cfg["members_file"], dtype=str, encoding="utf-8-sig", keep_default_na=False)
    members = members[members["対象"].str.strip().isin(["1", "○", "TRUE", "true"])]

    att = load_csv(input_dir / files["attendance"], cols["attendance"], enc)
    wl = load_csv(input_dir / files["workload"], cols["workload"], enc)
    lv = load_csv(input_dir / files["leave_requests"], cols["leave_requests"], enc)
    hw = load_csv(input_dir / files["holiday_work_requests"], cols["holiday_work_requests"], enc, required=False)
    cp = load_csv(input_dir / files["completion"], cols["completion"], enc)

    # 対象月のみに絞る
    in_month = lambda d: d is not None and d.year == year and d.month == mon  # noqa: E731
    att, wl, lv = att[att["date"].map(in_month)], wl[wl["date"].map(in_month)], lv[lv["date"].map(in_month)]
    hw = hw[hw["date"].map(in_month)] if len(hw) else hw

    workdays, holidays = business_days(year, mon, cfg.get("calendar", {}))
    tw_weights = rules["telework_weights"]
    leave_types = rules["leave_types"]
    leave_codes = set(rules["leave_task_codes"])
    approved = set(rules["approved_statuses"])
    done_vals = set(map(str, rules["done_values"]))
    tol = float(rules.get("diff_tolerance_hours", 0))

    findings: list[Finding] = []
    ev = Evidence()
    summary = []

    for _, m in members.iterrows():
        eid, name = m["社員番号"].strip(), m["氏名"].strip()
        status = {c: "OK" for c, _ in CHECKS}

        def ng(cid, date, msg, evd):
            status[cid] = "NG"
            findings.append(Finding(eid, name, cid, str(date or ""), msg, evd))

        a = att[att["emp_id"] == eid].copy()
        a["hours"] = a["work_hours"].map(to_hours)
        w = wl[wl["emp_id"] == eid].copy()
        w["hours"] = w["hours"].map(to_hours)
        w["is_leave"] = w["task"].isin(leave_codes) | w["project"].isin(leave_codes)
        l_req = lv[(lv["emp_id"] == eid) & lv["status"].isin(approved)]
        l_all = lv[lv["emp_id"] == eid]
        h_req = hw[(hw["emp_id"] == eid) & hw["status"].isin(approved)] if len(hw) else hw
        a_by_date = {r["date"]: r for _, r in a.iterrows()}

        # ---- C1 勤怠入力: 営業日すべてに出退勤 or 休暇区分があること
        for d in workdays:
            r = a_by_date.get(d)
            has_time = r is not None and not blank(r["start"]) and not blank(r["end"])
            has_leave = r is not None and not blank(r["leave_type"]) and leave_types.get(r["leave_type"], {}).get("days", 0) >= 1
            ok = has_time or has_leave
            ev.add("C1", 社員番号=eid, 氏名=name, 日付=d, 出勤=r["start"] if r is not None else "(行なし)",
                   退勤=r["end"] if r is not None else "", 休暇区分=r["leave_type"] if r is not None else "",
                   判定="OK" if ok else "NG")
            if not ok:
                ng("C1", d, f"{d:%m/%d} の勤怠が未入力です（出退勤時刻または休暇区分を入力してください）",
                   "勤怠データなし" if r is None else f"出勤={r['start']} 退勤={r['end']} 休暇区分={r['leave_type']}")
        if a.empty:
            status["C1"] = "NG"

        # ---- C2 在宅勤務日数（半日=0.5）
        total = 0.0
        for _, r in a.sort_values("date").iterrows():
            wt = float(tw_weights.get(str(r["location"]).strip(), 0))
            if wt:
                total += wt
                ev.add("C2", 社員番号=eid, 氏名=name, 日付=r["date"], 勤務場所=r["location"], 換算日数=wt, 累計=total)
        ev.add("C2", 社員番号=eid, 氏名=name, 日付="合計", 勤務場所="", 換算日数=total,
               累計=f"上限 {rules['telework_limit_days']} 日 → {'NG' if total > rules['telework_limit_days'] else 'OK'}")
        if total > rules["telework_limit_days"]:
            ng("C2", "", f"在宅勤務が {total:g} 日あり、月上限 {rules['telework_limit_days']} 日を超えています",
               f"在宅合計 {total:g} 日（半日在宅=0.5日換算）")

        # ---- C3 工数入力 / C5 差異 / C7 休暇工数 / C8 休日出勤（日別）
        w_sum = w.groupby("date")["hours"].sum().to_dict()
        w_work = w[~w["is_leave"]].groupby("date")["hours"].sum().to_dict()
        w_leave = w[w["is_leave"]].groupby("date")["hours"].sum().to_dict()
        for d in sorted(set(a_by_date) | set(w_sum)):
            r = a_by_date.get(d)
            att_h = to_hours(r["work_hours"]) if r is not None else 0.0
            wk_h, lv_h = w_work.get(d, 0.0), w_leave.get(d, 0.0)

            # C3 勤務実績がある日に工数が入っているか
            if att_h > 0:
                ok = wk_h > 0
                ev.add("C3", 社員番号=eid, 氏名=name, 日付=d, 勤怠実労働=fmt_h(att_h), 工数_業務=fmt_h(wk_h), 判定="OK" if ok else "NG")
                if not ok:
                    ng("C3", d, f"{d:%m/%d} の工数が未入力です（勤怠 {fmt_h(att_h)}）", f"勤怠実労働={fmt_h(att_h)} 工数=0:00")

            # C5 勤怠と工数の差異（休暇工数を除く業務工数 vs 実労働時間）
            diff = wk_h - att_h
            ok = abs(diff) <= tol + 1e-9
            ev.add("C5", 社員番号=eid, 氏名=name, 日付=d, 勤怠実労働=fmt_h(att_h), 工数_業務=fmt_h(wk_h),
                   差異=fmt_h(diff), 判定="OK" if ok else "NG")
            if not ok and not (att_h > 0 and wk_h == 0):  # 未入力はC3で指摘済み
                ng("C5", d, f"{d:%m/%d} の勤怠（{fmt_h(att_h)}）と工数（{fmt_h(wk_h)}）が {fmt_h(abs(diff))} ずれています",
                   f"勤怠実労働={fmt_h(att_h)} 業務工数={fmt_h(wk_h)} 差異={fmt_h(diff)}")

            # C7 休暇工数
            lt = "" if r is None or blank(r["leave_type"]) else str(r["leave_type"]).strip()
            need = float(leave_types.get(lt, {}).get("hours", 0)) if lt else 0.0
            if lt or lv_h:
                ok = abs(lv_h - need) <= 1e-9
                ev.add("C7", 社員番号=eid, 氏名=name, 日付=d, 休暇区分=lt or "(なし)", 必要休暇工数=fmt_h(need),
                       入力休暇工数=fmt_h(lv_h), 判定="OK" if ok else "NG")
                if not ok:
                    ng("C7", d, f"{d:%m/%d} の休暇工数が誤っています（{lt or '休暇なし'}: 必要 {fmt_h(need)} / 入力 {fmt_h(lv_h)}）",
                       f"休暇区分={lt or 'なし'} 休暇工数={fmt_h(lv_h)} 必要={fmt_h(need)}")

            # C8 休日出勤
            if d in holidays and att_h > 0:
                reqs = h_req[h_req["date"] == d] if len(h_req) else h_req
                ok = len(reqs) > 0
                ev.add("C8", 社員番号=eid, 氏名=name, 日付=d, 曜日="月火水木金土日"[d.weekday()], 勤怠実労働=fmt_h(att_h),
                       休日出勤申請="承認済あり" if ok else "なし", 判定="OK" if ok else "NG")
                if not ok:
                    ng("C8", d, f"{d:%m/%d}（休日）に勤務 {fmt_h(att_h)} がありますが、休日出勤申請（承認済）がありません",
                       f"勤怠実労働={fmt_h(att_h)} 休日出勤申請=なし")
        if a.empty or w.empty:
            status["C3"] = "NG" if w.empty else status["C3"]
            if w.empty:
                ng("C3", "", "対象月の工数が1件も入力されていません", "工数データ 0 件")

        # ---- C4 完了チェック
        c = cp[cp["emp_id"] == eid]
        a_done = (not c.empty) and str(c.iloc[0]["attendance_done"]).strip() in done_vals
        w_done = (not c.empty) and str(c.iloc[0]["workload_done"]).strip() in done_vals
        ev.add("C4", 社員番号=eid, 氏名=name, 勤怠完了=c.iloc[0]["attendance_done"] if not c.empty else "(データなし)",
               工数完了=c.iloc[0]["workload_done"] if not c.empty else "(データなし)",
               判定="OK" if a_done and w_done else "NG")
        if not a_done:
            ng("C4", "", "勤怠の完了チェックが付いていません", f"勤怠完了={c.iloc[0]['attendance_done'] if not c.empty else 'データなし'}")
        if not w_done:
            ng("C4", "", "工数の完了チェックが付いていません", f"工数完了={c.iloc[0]['workload_done'] if not c.empty else 'データなし'}")

        # ---- C6 有給（休暇）と申請の一致
        att_leave = {d: str(r["leave_type"]).strip() for d, r in a_by_date.items() if not blank(r["leave_type"])}
        req_leave = {r["date"]: str(r["leave_type"]).strip() for _, r in l_req.iterrows()}
        for d in sorted(set(att_leave) | set(req_leave)):
            al, rl = att_leave.get(d, ""), req_leave.get(d, "")
            ok = al == rl
            other = l_all[(l_all["date"] == d) & ~l_all["status"].isin(approved)]
            ev.add("C6", 社員番号=eid, 氏名=name, 日付=d, 勤怠の休暇区分=al or "(なし)", 承認済申請=rl or "(なし)",
                   未承認申請="/".join(other["status"]) or "", 判定="OK" if ok else "NG")
            if ok:
                continue
            if al and not rl:
                note = f"（申請状態: {'/'.join(other['status'])}）" if len(other) else ""
                msg = f"{d:%m/%d} 勤怠は「{al}」ですが、承認済の休暇申請がありません{note}"
            elif rl and not al:
                msg = f"{d:%m/%d} 休暇申請「{rl}」がありますが、勤怠に休暇区分が入っていません"
            else:
                msg = f"{d:%m/%d} 勤怠の休暇区分「{al}」と休暇申請「{rl}」が一致しません"
            ng("C6", d, msg, f"勤怠={al or 'なし'} 申請={rl or 'なし'}")

        summary.append({"社員番号": eid, "氏名": name, "所属": m.get("所属", ""), "メール": m.get("メール", ""),
                        **{f"{cid} {cname}": status[cid] for cid, cname in CHECKS},
                        "在宅日数": total, "指摘件数": sum(1 for f in findings if f.emp_id == eid)})

    return summary, findings, ev, {"workdays": len(workdays), "holidays": sorted(holidays)}


# ------------------------------------------------------------------ output
def write_outputs(month, input_dir, out_dir, cfg, summary, findings, ev, meta):
    out_dir.mkdir(parents=True, exist_ok=True)
    ev_dir = out_dir / "evidence"
    raw_dir = ev_dir / "input_snapshot"
    raw_dir.mkdir(parents=True, exist_ok=True)

    # 入力ファイルのスナップショットとハッシュ（改ざん・差し替え検知用）
    manifest = []
    for p in sorted(input_dir.rglob("*")):  # fetch.py の画面スクリーンショット等も含める
        if p.is_file():
            rel = p.relative_to(input_dir)
            (raw_dir / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, raw_dir / rel)
            manifest.append({"file": str(rel), "sha256": sha256(p), "bytes": p.stat().st_size})
    shutil.copy2(BASE / cfg["members_file"], raw_dir / Path(cfg["members_file"]).name)
    manifest.append({"file": cfg["members_file"], "sha256": sha256(BASE / cfg["members_file"])})
    run_info = {
        "対象月": month, "実行日時": dt.datetime.now().isoformat(timespec="seconds"),
        "実行者": getpass.getuser(), "入力フォルダ": str(input_dir), "営業日数": meta["workdays"],
        "休日": [str(d) for d in meta["holidays"]], "設定": cfg["rules"], "入力ファイル": manifest,
    }
    (ev_dir / "run_info.json").write_text(json.dumps(run_info, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    # Excel レポート
    xlsx = out_dir / f"勤怠チェック結果_{month}.xlsx"
    fdf = pd.DataFrame([f.__dict__ for f in findings]).rename(columns={
        "emp_id": "社員番号", "name": "氏名", "check_id": "チェック", "date": "該当日", "message": "指摘内容", "evidence": "根拠データ"})
    if fdf.empty:
        fdf = pd.DataFrame(columns=["社員番号", "氏名", "チェック", "該当日", "指摘内容", "根拠データ"])
    names = dict(CHECKS)
    fdf.insert(3, "チェック項目", fdf["チェック"].map(names))
    fdf = fdf.sort_values(["社員番号", "チェック", "該当日"], kind="stable")
    fdf["対応状況"] = ""
    fdf["確認者"] = ""

    with pd.ExcelWriter(xlsx, engine="openpyxl") as xw:
        pd.DataFrame(summary).to_excel(xw, sheet_name="サマリ", index=False)
        fdf.to_excel(xw, sheet_name="指摘一覧", index=False)
        for cid, cname in CHECKS:
            pd.DataFrame(ev.rows[cid]).to_excel(xw, sheet_name=f"{cid}_{cname}"[:31], index=False)
        pd.DataFrame([{"項目": k, "値": json.dumps(v, ensure_ascii=False, default=str) if isinstance(v, (list, dict)) else v}
                      for k, v in run_info.items()]).to_excel(xw, sheet_name="実行情報", index=False)
    _style(xlsx)

    # メンバー別の連絡文
    msg_dir = out_dir / "連絡文"
    msg_dir.mkdir(exist_ok=True)
    for s in summary:
        mine = [f for f in findings if f.emp_id == s["社員番号"]]
        if not mine:
            continue
        lines = [f"{s['氏名']} さん", "", f"{month[:4]}年{int(month[5:])}月の勤怠チェックで、以下の修正が必要な箇所がありました。",
                 "お手数ですが OBPM Neo で修正をお願いします。", ""]
        for cid, cname in CHECKS:
            items = [f for f in mine if f.check_id == cid]
            if items:
                lines.append(f"■ {cname}")
                lines += [f"  ・{f.message}" for f in items]
                lines.append("")
        lines.append("修正後、勤怠・工数の完了チェックを付けてご連絡ください。")
        (msg_dir / f"{s['社員番号']}_{s['氏名'].replace(' ', '')}.txt").write_text("\n".join(lines), encoding="utf-8")
    return xlsx


def _style(xlsx: Path):
    from openpyxl import load_workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = load_workbook(xlsx)
    red, green, head = PatternFill("solid", fgColor="F8CBAD"), PatternFill("solid", fgColor="C6EFCE"), PatternFill("solid", fgColor="D9E1F2")
    for ws in wb.worksheets:
        ws.freeze_panes = "A2"
        for c in ws[1]:
            c.font, c.fill = Font(bold=True), head
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if c.value == "NG":
                    c.fill = red
                elif c.value == "OK":
                    c.fill = green
        for col in ws.columns:
            width = max(len(str(c.value or "")) for c in col)
            ws.column_dimensions[col[0].column_letter].width = min(max(8, width * 1.8), 80)
        if ws.title == "指摘一覧":
            for c in ws["F"]:
                c.alignment = Alignment(wrap_text=True)
    wb.save(xlsx)


def main():
    ap = argparse.ArgumentParser(description="月次勤怠チェック")
    ap.add_argument("month", help="対象月 YYYY-MM")
    ap.add_argument("--input", help="入力フォルダ（既定: input/YYYY-MM）")
    ap.add_argument("--output", help="出力フォルダ（既定: output/YYYY-MM_実行日時）")
    ap.add_argument("--config", default=str(BASE / "config.yaml"))
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    input_dir = Path(args.input) if args.input else BASE / "input" / args.month
    out_dir = Path(args.output) if args.output else BASE / "output" / f"{args.month}_{dt.datetime.now():%Y%m%d_%H%M%S}"

    summary, findings, ev, meta = run_checks(args.month, input_dir, cfg)
    xlsx = write_outputs(args.month, input_dir, out_dir, cfg, summary, findings, ev, meta)

    print(f"対象月: {args.month}  営業日: {meta['workdays']}日  対象者: {len(summary)}名  指摘: {len(findings)}件")
    for s in summary:
        ngs = [k for k, v in s.items() if v == "NG"]
        print(f"  {s['社員番号']} {s['氏名']:<8} 在宅{s['在宅日数']:>4g}日  {'OK' if not ngs else 'NG: ' + ', '.join(ngs)}")
    print(f"結果: {xlsx}")


if __name__ == "__main__":
    main()

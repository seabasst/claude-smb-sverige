#!/usr/bin/env python3
"""Saldon och periodrörelser per konto ur en SIE4-fil från Bokio.

Bokio MCP:ns bokio_journal_entries_list saknar datumfilter och det finns inga
verktyg för resultat- eller balansrapport. SIE-filen för räkenskapsåret har
hela huvudboken, så alla skills räknar ur den.

  python3 sie_saldon.py --env-file ~/bokio-mcp/.env --from 2026-10-01 --to 2026-12-31 --konton 2610-2650
  python3 sie_saldon.py --file bokforing.se --from 2026-11-01 --to 2026-11-30 --rader --konton 2614,2645
  python3 sie_saldon.py --selftest

Utan --file hämtas SIE-filen från Bokio med BOKIO_INTEGRATION_TOKEN och
BOKIO_COMPANY_ID (miljö eller --env-file). Bara läsning, inga skrivningar.
Belopp: debet positivt, kredit negativt (SIE-standard).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from collections import defaultdict
from datetime import date
from decimal import Decimal

TOKEN_RE = re.compile(r'"(?:\\.|[^"\\])*"|\{[^}]*\}|\S+')


def unquote(t: str) -> str:
    return t[1:-1].replace('\\"', '"') if t.startswith('"') else t


def parse_date(s: str) -> date:
    return date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def parse(text: str) -> dict:
    """Year 0 only. #TRANS counts; #RTRANS/#BTRANS skipped (4B repeats added rows as #TRANS)."""
    names, ib, ub, res, trans = {}, defaultdict(Decimal), {}, {}, []
    rar0 = None
    ver = None
    for line in text.splitlines():
        tok = [unquote(t) for t in TOKEN_RE.findall(line.strip())]
        if not tok:
            continue
        tag = tok[0]
        if tag == "#KONTO":
            names[tok[1]] = tok[2] if len(tok) > 2 else ""
        elif tag == "#RAR" and tok[1] == "0":
            rar0 = (parse_date(tok[2]), parse_date(tok[3]))
        elif tag == "#IB" and tok[1] == "0":
            ib[tok[2]] += Decimal(tok[3])
        elif tag == "#UB" and tok[1] == "0":
            ub[tok[2]] = Decimal(tok[3])
        elif tag == "#RES" and tok[1] == "0":
            res[tok[2]] = Decimal(tok[3])
        elif tag == "#VER":
            ver = {"serie": tok[1], "nr": tok[2], "datum": parse_date(tok[3]),
                   "text": tok[4] if len(tok) > 4 else ""}
        elif tag == "#TRANS" and ver:
            trans.append({**ver, "konto": tok[1], "belopp": Decimal(tok[3])})
    return {"namn": names, "ib": ib, "ub": ub, "res": res, "trans": trans, "rar": rar0}


def kontroll(sie: dict) -> list[str]:
    """File's own #UB/#RES must equal IB + all #TRANS. A mismatch means a parse error or a broken file."""
    year = defaultdict(Decimal)
    for t in sie["trans"]:
        year[t["konto"]] += t["belopp"]
    fel = []
    for k, v in sie["ub"].items():
        if sie["ib"][k] + year[k] != v:
            fel.append(f"{k}: IB+rörelse {sie['ib'][k] + year[k]} men #UB {v}")
    for k, v in sie["res"].items():
        if year[k] != v:
            fel.append(f"{k}: rörelse {year[k]} men #RES {v}")
    return fel


def in_range(konto: str, ranges: list[tuple[int, int]]) -> bool:
    return not ranges or any(lo <= int(konto) <= hi for lo, hi in ranges)


def summera(sie: dict, fr: date, to: date, ranges: list[tuple[int, int]]) -> list[dict]:
    per, cum = defaultdict(Decimal), defaultdict(Decimal)
    for t in sie["trans"]:
        if t["datum"] <= to:
            cum[t["konto"]] += t["belopp"]
            if t["datum"] >= fr:
                per[t["konto"]] += t["belopp"]
    konton = sorted(set(per) | {k for k, v in sie["ib"].items() if v} | set(cum), key=int)
    rows = []
    for k in konton:
        if not in_range(k, ranges):
            continue
        balans = int(k) < 3000
        saldo = (sie["ib"][k] if balans else 0) + cum[k]
        if per[k] or saldo:
            rows.append({"konto": k, "namn": sie["namn"].get(k, ""), "ib": sie["ib"][k] if balans else Decimal(0),
                         "period": per[k], "saldo_to": saldo})
    return rows


def ranges_arg(s: str | None) -> list[tuple[int, int]]:
    out = []
    for part in (s or "").split(","):
        if part:
            lo, _, hi = part.partition("-")
            out.append((int(lo), int(hi or lo)))
    return out


def load_env(path: str) -> None:
    for line in open(os.path.expanduser(path), encoding="utf-8"):
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.strip().split("=", 1)
            os.environ.setdefault(k, v.strip('"'))


def fetch(fr: date) -> bytes:
    base = os.environ.get("BOKIO_BASE_URL") or "https://api.bokio.se/v1"
    tok, cid = os.environ["BOKIO_INTEGRATION_TOKEN"], os.environ["BOKIO_COMPANY_ID"]

    def get(path: str):
        req = urllib.request.Request(f"{base}/companies/{cid}{path}", headers={"Authorization": f"Bearer {tok}"})
        return urllib.request.urlopen(req, timeout=120).read()

    years = json.loads(get("/fiscal-years?pageSize=100"))["items"]
    fy = next((y for y in years if y["startDate"] <= fr.isoformat() <= y["endDate"]), None)
    if not fy:
        sys.exit(f"Inget räkenskapsår i Bokio täcker {fr}")
    return get(f"/sie/{fy['id']}/download")


def decode(raw: bytes) -> str:
    # SIE standard is PC8 (cp437); fall back to utf-8 if the file says otherwise.
    head = raw[:500].decode("ascii", "ignore")
    return raw.decode("cp437" if "PC8" in head else "utf-8", errors="replace")


SAMPLE = """#FLAGGA 0
#FORMAT PC8
#RAR 0 20260101 20261231
#KONTO 1930 "Foretagskonto"
#KONTO 2645 "Ber ingaende moms utlandska"
#KONTO 2614 "Utg moms omvand 25%"
#KONTO 6540 "IT-tjanster"
#IB 0 1930 1000.00
#UB 0 1930 750.00
#UB 0 2645 50.00
#UB 0 2614 -50.00
#RES 0 6540 200.00
#VER A 1 20261005 "Vercel okt"
{
#TRANS 6540 {} 200.00
#TRANS 1930 {} -200.00
#TRANS 2645 {} 50.00
#TRANS 2614 {} -50.00
}
#VER A 2 20261110 "Ranta \\"bank\\""
{
#RTRANS 1930 {} -50.00
#TRANS 1930 {} -50.00
#BTRANS 1930 {} -999.00
#TRANS 1930 {} 0.00
}
"""


def selftest() -> None:
    sie = parse(SAMPLE)
    rows = {r["konto"]: r for r in summera(sie, date(2026, 10, 1), date(2026, 10, 31), [])}
    assert rows["2645"]["period"] == Decimal("50.00"), rows
    assert rows["1930"]["saldo_to"] == Decimal("800.00"), rows["1930"]
    assert sum(r["period"] for r in rows.values()) == 0
    nov = {r["konto"]: r for r in summera(sie, date(2026, 11, 1), date(2026, 11, 30), [(1930, 1930)])}
    assert list(nov) == ["1930"] and nov["1930"]["period"] == Decimal("-50.00"), nov
    assert sie["trans"][-1]["text"] == 'Ranta "bank"'
    sie["ub"]["1930"] = Decimal("700.00")
    assert kontroll(sie) == ["1930: IB+rörelse 750.00 men #UB 700.00"], kontroll(sie)
    print("selftest ok")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file")
    ap.add_argument("--env-file")
    ap.add_argument("--from", dest="fr")
    ap.add_argument("--to")
    ap.add_argument("--konton", help="t.ex. 2610-2650,3000-3999")
    ap.add_argument("--rader", action="store_true", help="lista verifikationsrader i perioden")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not (a.fr and a.to):
        ap.error("--from och --to krävs")
    fr, to = date.fromisoformat(a.fr), date.fromisoformat(a.to)
    if a.env_file:
        load_env(a.env_file)
    sie = parse(decode(open(a.file, "rb").read() if a.file else fetch(fr)))
    if sie["rar"] and not (sie["rar"][0] <= fr <= to <= sie["rar"][1]):
        sys.exit(f"Perioden ligger utanför räkenskapsåret {sie['rar'][0]} till {sie['rar'][1]}; kör en gång per år")
    fel = kontroll(sie)
    ranges = ranges_arg(a.konton)
    rows = summera(sie, fr, to, ranges)
    if a.json:
        print(json.dumps({"rader": rows, "kontrollfel": fel}, default=str, ensure_ascii=False, indent=1))
        return
    print(f"konto\tnamn\tib\tperiod {fr}..{to}\tsaldo {to}")
    for r in rows:
        print(f"{r['konto']}\t{r['namn']}\t{r['ib']}\t{r['period']}\t{r['saldo_to']}")
    print(f"summa period\t\t\t{sum(r['period'] for r in rows)}")
    if a.rader:
        print("\nserie\tnr\tdatum\ttext\tkonto\tbelopp")
        for t in sie["trans"]:
            if fr <= t["datum"] <= to and in_range(t["konto"], ranges):
                print(f"{t['serie']}\t{t['nr']}\t{t['datum']}\t{t['text']}\t{t['konto']}\t{t['belopp']}")
    print(f"\nKontroll mot filens #UB/#RES: {'OK' if not fel else str(len(fel)) + ' FEL'}", file=sys.stderr)
    for f in fel[:20]:
        print("  " + f, file=sys.stderr)


if __name__ == "__main__":
    main()

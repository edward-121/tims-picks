"""Tim Hortons Hockey Challenge helper.

Data sources (public, no key):
  - NHL API (api-web.nhle.com): player season stats, game logs, schedule, standings
  - ESPN (site.api.espn.com): current injury report

Commands:
  python solver.py update                 # download stats + injuries, log injury changes
  python solver.py injuries [--team EDM]  # show current injuries and recent changes
  python solver.py pick [groups.txt] [--date YYYY-MM-DD]   # rank each group, pick best
"""
import argparse
import csv
import datetime as dt
import json
import re
import sys
import time
import unicodedata
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
PLAYERS_F = DATA / "players.json"
STANDINGS_F = DATA / "standings.json"
INJURIES_F = DATA / "injuries.json"
INJURY_LOG = DATA / "injury_history.csv"
PICKS_LOG = DATA / "picks_history.csv"
NHL = "https://api-web.nhle.com/v1"
ESPN_INJ = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/injuries"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def get(url, retries=3):
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except Exception as e:
            if i == retries - 1:
                raise RuntimeError(f"GET {url} failed: {e}")
            time.sleep(1.5 * (i + 1))


def norm(name):
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return " ".join(s.replace(".", " ").replace("-", " ").replace("'", "").split())


def load(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save(path, obj):
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------- update
def update():
    print("Fetching standings...")
    st = get(f"{NHL}/standings/now")["standings"]
    teams = {}
    for t in st:
        ab = t["teamAbbrev"]["default"]
        gp = max(t["gamesPlayed"], 1)
        teams[ab] = {"name": t["teamName"]["default"], "gp": gp,
                     "ga_per_game": t["goalAgainst"] / gp, "gf_per_game": t["goalFor"] / gp,
                     "ga_l10": t["l10GoalsAgainst"] / max(t["l10GamesPlayed"], 1)}

    players, season = {}, None
    for ab in sorted(teams):
        print(f"  skaters {ab}")
        cs = get(f"{NHL}/club-stats/{ab}/now")
        season = season or cs.get("season")
        for s in cs["skaters"]:
            name = f"{s['firstName']['default']} {s['lastName']['default']}"
            gp = max(s["gamesPlayed"], 1)
            players[str(s["playerId"])] = {
                "id": s["playerId"], "name": name, "team": ab, "pos": s["positionCode"],
                "gp": s["gamesPlayed"], "goals": s["goals"], "assists": s["assists"],
                "points": s["points"], "ppg_goals": s["powerPlayGoals"], "shots": s["shots"],
                "ppg": s["points"] / gp, "gpg": s["goals"] / gp, "spg": s["shots"] / gp,
                "pp_gpg": s["powerPlayGoals"] / gp, "toi": s["avgTimeOnIcePerGame"] / 60,
            }
    print("Fetching team defence stats...")
    summ = get(f"https://api.nhle.com/stats/rest/en/team/summary?cayenneExp=seasonId={season}%20and%20gameTypeId=2")["data"]
    by_name = {norm(d["teamFullName"]): d for d in summ}
    for ab, t in teams.items():
        d = by_name.get(norm(t["name"]))
        if d:
            t["shots_against"] = d["shotsAgainstPerGame"]
            t["pk_pct"] = d["penaltyKillPct"]
        else:
            print(f"  warning: no defence stats matched for {ab} ({t['name']})")
    save(STANDINGS_F, teams)
    save(PLAYERS_F, {"updated": dt.datetime.now().isoformat(timespec="minutes"), "players": players})
    print(f"Saved {len(players)} skaters.")
    update_injuries()


def update_injuries():
    print("Fetching injuries (ESPN)...")
    raw = get(ESPN_INJ)
    current = {}
    for team in raw.get("injuries", []):
        for inj in team.get("injuries", []):
            a = inj.get("athlete", {})
            name = a.get("displayName", "?")
            current[norm(name)] = {
                "name": name, "team": team.get("displayName", ""),
                "status": inj.get("status", ""), "comment": inj.get("shortComment", ""),
                "detail": (inj.get("details") or {}).get("type", ""),
                "return": (inj.get("details") or {}).get("returnDate", ""),
                "reported": inj.get("date", ""),
            }
    prev = load(INJURIES_F, {}).get("players", {})
    now = dt.datetime.now().isoformat(timespec="minutes")
    changes = []
    for k, v in current.items():
        if k not in prev:
            changes.append((now, v["name"], v["team"], "NEW", v["status"], v["detail"]))
        elif prev[k]["status"] != v["status"]:
            changes.append((now, v["name"], v["team"], f"{prev[k]['status']} -> {v['status']}", v["status"], v["detail"]))
    for k, v in prev.items():
        if k not in current:
            changes.append((now, v["name"], v["team"], "CLEARED", "Healthy", ""))
    new_file = not INJURY_LOG.exists()
    with INJURY_LOG.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["logged", "player", "team", "change", "status", "injury"])
        w.writerows(changes)
    save(INJURIES_F, {"updated": now, "players": current})
    print(f"{len(current)} players on injury report, {len(changes)} changes logged.")
    for c in changes[:40]:
        print(f"  {c[3]:<28} {c[1]} ({c[2]}) {c[5]}")


def show_injuries(team=None):
    inj = load(INJURIES_F)
    if not inj:
        sys.exit("No injury data. Run: python solver.py update")
    print(f"Injury report (updated {inj['updated']})\n")
    rows = sorted(inj["players"].values(), key=lambda r: (r["team"], r["name"]))
    for r in rows:
        if team and team.lower() not in r["team"].lower():
            continue
        print(f"{r['team']:<24} {r['name']:<24} {r['status']:<18} {r['detail']:<14} {r['return']}")
    if INJURY_LOG.exists():
        lines = INJURY_LOG.read_text(encoding="utf-8").strip().splitlines()[1:]
        print(f"\nLast changes ({len(lines)} total in {INJURY_LOG.name}):")
        for l in lines[-15:]:
            print("  " + l)


# ---------------------------------------------------------------- pick
def parse_groups(path):
    groups, cur = [], None
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("group"):
            cur = []
            groups.append(cur)
        else:
            if cur is None:
                cur = []
                groups.append(cur)
            cur.append(line)
    return groups


TEAM_HINTS = {}  # player name -> team shown on the copied page (handles recent trades)
GROUP_HEADER = re.compile(r"^(group|tier|pick|set)\s*#?\s*\d\b|^(first|second|third)\s+(group|pick)\b", re.I)


def read_clipboard():
    import tkinter
    r = tkinter.Tk(); r.withdraw()
    try:
        return r.clipboard_get()
    finally:
        r.destroy()


def groups_from_text(text, players):
    """Find player names in copied page text; split into groups at 'Group N'-style headers."""
    full, short = {}, {}
    for p in players.values():
        n = norm(p["name"])
        if p["gp"] >= full.get(n, {}).get("gp", -1):
            full[n] = p
        parts = n.split()
        short.setdefault(f"{parts[0][0]} {parts[-1]}", []).append(p)
    keys = sorted(full, key=len, reverse=True)
    groups, cur, seen = [], [], set()
    TEAM_HINTS.clear()
    for line in text.splitlines():
        if GROUP_HEADER.search(line.strip()):
            if cur:
                groups.append(cur)
            cur = []
            continue
        tm = re.match(r"^\s*([A-Z]{3})\s*logo", line)  # "DAL logoM. Rantanen"
        team = tm.group(1) if tm else None
        line = re.sub(r"^\s*[A-Z]{3}\s*logo", " ", line)
        n = f" {norm(line)} "
        for k in keys:
            if f" {k} " in n and full[k]["name"] not in seen:
                cur.append(full[k]["name"]); seen.add(full[k]["name"])
                n = n.replace(f" {k} ", " ")
        w = n.split()
        for i in range(len(w) - 1):  # "C. McDavid" style (also 2-word last names)
            if len(w[i]) != 1:
                continue
            for last in (" ".join(w[i + 1:i + 3]), w[i + 1]):
                cands = short.get(f"{w[i]} {last}", [])
                if len(cands) > 1 and team and any(c["team"] == team for c in cands):
                    cands = [c for c in cands if c["team"] == team]
                if len(cands) == 1:
                    if cands[0]["name"] not in seen:
                        cur.append(cands[0]["name"]); seen.add(cands[0]["name"])
                        if team:
                            TEAM_HINTS[cands[0]["name"]] = team
                    break
    if cur:
        groups.append(cur)
    return groups


def find_player(name, players):
    n = norm(name)
    exact = [p for p in players.values() if norm(p["name"]) == n]
    if not exact:  # fall back to last-name match (+ first initial if given)
        parts = n.split()
        exact = [p for p in players.values() if norm(p["name"]).split()[-1] == parts[-1]
                 and (len(parts) == 1 or norm(p["name"])[0] == parts[0][0])]
    return max(exact, key=lambda p: p["gp"]) if exact else None


def games_on(date):
    data = get(f"{NHL}/schedule/{date}")
    opp = {}
    for day in data.get("gameWeek", []):
        if day["date"] != date:
            continue
        for g in day["games"]:
            h, a = g["homeTeam"]["abbrev"], g["awayTeam"]["abbrev"]
            opp[h] = (a, True)
            opp[a] = (h, False)
    return opp


def recent_form(pid, n):
    try:
        log = get(f"{NHL}/player/{pid}/game-log/now").get("gameLog", [])[:n]
    except RuntimeError:
        return None, None
    if not log:
        return None, None
    return sum(g["points"] for g in log) / len(log), sum(g["goals"] for g in log) / len(log)


def matchup_factor(p, opp, league, cfg):
    """Multiply (opponent stat / league average) ** weight for each defence stat.
    Bigger than 1 = easier matchup. Penalty kill counts in proportion to the player's PP-goal share."""
    w = cfg.get("opponent_defense", {})
    f, parts = 1.0, []
    for key, label in (("ga_per_game", "GA/G"), ("ga_l10", "GA/G L10"), ("shots_against", "SA/G")):
        if w.get(key) and opp.get(key) and league.get(key):
            f *= (opp[key] / league[key]) ** w[key]
            parts.append(f"{label} {opp[key]:.2f}" if key != "shots_against" else f"{label} {opp[key]:.1f}")
    if w.get("penalty_kill") and opp.get("pk_pct") and league.get("pk_pct") and p["goals"]:
        pp_share = p["ppg_goals"] / p["goals"]
        f *= ((1 - opp["pk_pct"]) / (1 - league["pk_pct"])) ** (w["penalty_kill"] * pp_share)
        parts.append(f"PK {opp['pk_pct']*100:.0f}%")
    return f, ", ".join(parts)


def score_player(p, cfg, teams, schedule, injuries, league):
    w = cfg["weights"]
    notes = []
    if p["gp"] < cfg["min_games_played"]:
        return None, f"only {p['gp']} GP"
    inj = injuries.get(norm(p["name"]))
    mult = 1.0
    if inj:
        if inj["status"] in cfg["exclude_injury_statuses"]:
            return None, f"INJURED: {inj['status']} {inj['detail']}".strip()
        mult *= cfg["penalize_injury_statuses"].get(inj["status"], 1.0)
        notes.append(f"{inj['status']}")
    game = schedule.get(p["team"])
    if not game and cfg["require_game_today"]:
        return None, "no game today"
    rp, rg = recent_form(p["id"], cfg["recent_games"])
    p["recent_ppg"] = rp if rp is not None else p["ppg"]
    p["recent_gpg"] = rg if rg is not None else p["gpg"]
    base = (w["season_points_per_game"] * p["ppg"]
            + w["recent_points_per_game"] * p["recent_ppg"]
            + w["season_goals_per_game"] * p["gpg"]
            + w.get("recent_goals_per_game", 0) * p["recent_gpg"]
            + w["shots_per_game"] * p["spg"]
            + w["toi_minutes_per_game"] * p["toi"]
            + w["powerplay_goals_per_game"] * p["pp_gpg"])
    if game:
        opp, home = game
        f, detail = matchup_factor(p, teams.get(opp, {}), league, cfg)
        mult *= f
        if home:
            mult *= 1 + cfg["home_bonus"]
        notes.insert(0, f"{'vs' if home else '@'} {opp} x{f:.2f} ({detail})")
    return base * mult, ", ".join(notes)


def load_context(date):
    cfg = load(ROOT / "config.json")
    pdata, teams = load(PLAYERS_F), load(STANDINGS_F)
    if not pdata:
        raise RuntimeError("No player data. Run: python solver.py update")
    league = {}
    for k in ("ga_per_game", "ga_l10", "shots_against", "pk_pct"):
        vals = [t[k] for t in teams.values() if t.get(k) is not None]
        if vals:
            league[k] = sum(vals) / len(vals)
    return {"cfg": cfg, "players": pdata["players"], "updated": pdata["updated"], "teams": teams,
            "league": league, "injuries": load(INJURIES_F, {}).get("players", {}),
            "schedule": games_on(date), "date": date}


def rank_groups(groups, ctx):
    """Returns [[{score, name, team, gp, ppg, gpg, note}, ...sorted best first], ...] per group."""
    out = []
    for names in groups:
        rows = []
        for name in names:
            p = find_player(name, ctx["players"])
            if not p:
                rows.append({"score": None, "name": name, "team": "?", "gp": None, "ppg": None,
                             "gpg": None, "note": "NOT FOUND - check spelling"})
                continue
            p = dict(p, team=TEAM_HINTS.get(p["name"], p["team"]))
            s, note = score_player(p, ctx["cfg"], ctx["teams"], ctx["schedule"], ctx["injuries"], ctx["league"])
            rows.append({"score": s, "name": p["name"], "team": p["team"], "gp": p["gp"],
                         "ppg": p["ppg"], "gpg": p["gpg"], "note": note})
        rows.sort(key=lambda r: -1 if r["score"] is None else r["score"], reverse=True)
        out.append(rows)
    return out


def log_picks(ranked, date):
    picks = [(date, gi, r[0]["name"], r[0]["team"], round(r[0]["score"], 3))
             for gi, r in enumerate(ranked, 1) if r and r[0]["score"] is not None]
    new_file = not PICKS_LOG.exists()
    with PICKS_LOG.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["date", "group", "player", "team", "score"])
        w.writerows(picks)


def pick(groups_file, date, from_clipboard=False):
    try:
        ctx = load_context(date)
    except RuntimeError as e:
        sys.exit(str(e))
    print(f"Date {date}: {len(ctx['schedule'])//2} games. Stats updated {ctx['updated']}.\n")
    if from_clipboard:
        text = Path(from_clipboard).read_text(encoding="utf-8") if isinstance(from_clipboard, str) else read_clipboard()
        groups = groups_from_text(text, ctx["players"])
        if not groups:
            sys.exit("No NHL player names found in the clipboard. Copy the page (Ctrl+A, Ctrl+C) and retry.")
        with (ROOT / "groups.txt").open("w", encoding="utf-8") as f:  # save so you can check/fix
            for gi, g in enumerate(groups, 1):
                f.write(f"Group {gi}\n" + "\n".join(g) + "\n\n")
        print(f"Read {len(groups)} group(s), {sum(map(len, groups))} players from clipboard (saved to groups.txt).")
    else:
        groups = parse_groups(groups_file)
    ranked = rank_groups(groups, ctx)
    for gi, rows in enumerate(ranked, 1):
        print(f"=== Group {gi} ===")
        print(f"{'score':>6}  {'player':<24}{'team':<5} {'GP':>3} {'P/GP':>5} {'G/GP':>5}  notes")
        for r in rows:
            sc = f"{r['score']:6.3f}" if r["score"] is not None else "   ---"
            st = f"{r['gp']:>3} {r['ppg']:5.2f} {r['gpg']:5.2f}" if r["gp"] is not None else " " * 15
            print(f"{sc}  {r['name']:<24}{r['team']:<5} {st}  {r['note']}")
        best = rows[0] if rows and rows[0]["score"] is not None else None
        print(f"  --> PICK: {best['name']} ({best['team']})\n" if best else "  --> no eligible player\n")
    log_picks(ranked, date)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("update")
    i = sub.add_parser("injuries"); i.add_argument("--team")
    pk = sub.add_parser("pick"); pk.add_argument("groups", nargs="?", default=str(ROOT / "groups.txt"))
    pk.add_argument("--date", default=dt.date.today().isoformat())
    pk.add_argument("--clipboard", "-c", action="store_true", help="read groups from copied page text")
    pk.add_argument("--text", help="read groups from a saved copy of the page (text file)")
    a = ap.parse_args()
    if a.cmd == "update":
        update()
    elif a.cmd == "injuries":
        show_injuries(a.team)
    else:
        pick(a.groups, a.date, a.text or a.clipboard)


if __name__ == "__main__":
    main()

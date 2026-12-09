"""Web page: paste the copied groups page, get picks.  Run:  streamlit run app.py

Picks are saved to data/saved_picks.json and shown unchanged on every load,
until someone pastes new groups or clicks "Refresh stats & re-pick".
"""
import datetime as dt

import streamlit as st

import solver

st.set_page_config(page_title="Tims Picks", page_icon="🏒", layout="wide")
st.title("🏒 Tims Hockey Challenge Picks")

SAVED_F = solver.DATA / "saved_picks.json"


def make_picks(groups, date, team_hints=None):
    if team_hints is not None:  # restore teams read from the pasted page (recent trades)
        solver.TEAM_HINTS.clear(); solver.TEAM_HINTS.update(team_hints)
    ctx = solver.load_context(date)
    ranked = solver.rank_groups(groups, ctx)
    solver.log_picks(ranked, date)
    saved = {"date": date, "groups": groups, "ranked": ranked, "team_hints": dict(solver.TEAM_HINTS),
             "stats_updated": ctx["updated"], "games": len(ctx["schedule"]) // 2,
             "picked_at": dt.datetime.now().isoformat(timespec="minutes")}
    solver.save(SAVED_F, saved)
    return saved


if not solver.PLAYERS_F.exists():
    with st.spinner("First run: downloading NHL stats and injury report (~30 s)..."):
        solver.update()

saved = solver.load(SAVED_F)

# ---------------------------------------------------------------- sidebar
with st.sidebar:
    date = st.date_input("Game date", dt.date.today()).isoformat()
    st.caption(f"Stats downloaded: {solver.load(solver.PLAYERS_F)['updated'].replace('T', ' ')}")
    if saved and st.button("🔄 Refresh stats & re-pick", type="primary",
                           help="Download fresh stats + injuries, then re-score the saved groups"):
        with st.spinner("Downloading fresh stats and injuries, then re-scoring..."):
            solver.update()
            saved = make_picks(saved["groups"], saved["date"], saved.get("team_hints", {}))
        st.success("Stats refreshed and players re-picked.")
    if st.button("Refresh stats only", help="Download fresh data without changing the saved picks"):
        with st.spinner("Downloading..."):
            solver.update()
        st.rerun()

# ---------------------------------------------------------------- new groups
with st.expander("Paste new groups", expanded=not saved):
    text = st.text_area("Paste the groups page here (Ctrl+A, Ctrl+C on https://hockeychallengehelper.com, then Ctrl+V)",
                        height=180)
    if st.button("Pick") and text.strip():
        groups = solver.groups_from_text(text, solver.load(solver.PLAYERS_F)["players"])
        if not groups:
            st.error("No NHL player names found. Copy the whole page and try again.")
        else:
            with st.spinner("Scoring players..."):
                saved = make_picks(groups, date)

# ---------------------------------------------------------------- saved picks
if saved:
    st.caption(f"Picks for **{saved['date']}** · made {saved['picked_at'].replace('T', ' ')} · "
               f"stats from {saved['stats_updated'].replace('T', ' ')} · {saved['games']} games")
    if saved["date"] != dt.date.today().isoformat():
        st.warning(f"These picks are for {saved['date']}, not today. Paste today's groups to re-pick.")
    ranked = saved["ranked"]
    cols = st.columns(len(ranked))
    for gi, (col, rows) in enumerate(zip(cols, ranked), 1):
        best = rows[0] if rows and rows[0]["score"] is not None else None
        col.metric(f"Group {gi}", best["name"] if best else "—",
                   f"{best['team']}  score {best['score']:.2f}" if best else None, delta_color="off")
    for gi, rows in enumerate(ranked, 1):
        with st.expander(f"Group {gi}: full ranking"):
            st.dataframe(
                [{"Score": round(r["score"], 3) if r["score"] is not None else None, "Player": r["name"],
                  "Team": r["team"], "GP": r["gp"],
                  "G/GP": round(r["gpg"], 2) if r["gpg"] is not None else None,
                  "P/GP": round(r["ppg"], 2) if r["ppg"] is not None else None, "Notes": r["note"]}
                 for r in rows],
                hide_index=True, width="stretch")
else:
    st.info("No picks yet. Paste today's groups above.")

with st.expander("Model settings (edit config.json to change)"):
    st.json(solver.load(solver.ROOT / "config.json"))

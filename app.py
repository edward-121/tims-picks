"""Web page: paste the copied groups page, get picks.  Run:  streamlit run app.py"""
import datetime as dt

import streamlit as st

import solver

st.set_page_config(page_title="Tims Picks", page_icon="🏒", layout="wide")
st.title("🏒 Tims Hockey Challenge Picks")

STALE_HOURS = 6


def data_age_hours():
    d = solver.load(solver.PLAYERS_F)
    if not d:
        return None
    return (dt.datetime.now() - dt.datetime.fromisoformat(d["updated"])).total_seconds() / 3600


with st.sidebar:
    date = st.date_input("Game date", dt.date.today()).isoformat()
    age = data_age_hours()
    st.caption("Stats: never downloaded" if age is None else f"Stats updated {age:.1f} h ago")
    force = st.button("Refresh stats & injuries now")

if force or age is None or age > STALE_HOURS:
    with st.spinner("Downloading NHL stats and injury report (~30 s)..."):
        solver.update()
    st.rerun() if force else None

text = st.text_area("Paste the groups page here (Ctrl+A, Ctrl+C on https://hockeychallengehelper.com, then Ctrl+V)", height=200)

if st.button("Pick", type="primary") and text.strip():
    with st.spinner("Scoring players..."):
        ctx = solver.load_context(date)
        groups = solver.groups_from_text(text, ctx["players"])
        if not groups:
            st.error("No NHL player names found. Copy the whole page and try again.")
            st.stop()
        ranked = solver.rank_groups(groups, ctx)
        solver.log_picks(ranked, date)

    st.caption(f"{date}: {len(ctx['schedule']) // 2} games • {sum(map(len, groups))} players in {len(groups)} groups")
    cols = st.columns(len(ranked))
    for gi, (col, rows) in enumerate(zip(cols, ranked), 1):
        best = rows[0] if rows and rows[0]["score"] is not None else None
        col.metric(f"Group {gi}", best["name"] if best else "—", f"{best['team']}  score {best['score']:.2f}" if best else None,
                   delta_color="off")

    for gi, rows in enumerate(ranked, 1):
        with st.expander(f"Group {gi}: full ranking", expanded=False):
            st.dataframe(
                [{"Score": round(r["score"], 3) if r["score"] is not None else None, "Player": r["name"],
                  "Team": r["team"], "GP": r["gp"],
                  "G/GP": round(r["gpg"], 2) if r["gpg"] is not None else None,
                  "P/GP": round(r["ppg"], 2) if r["ppg"] is not None else None, "Notes": r["note"]}
                 for r in rows],
                hide_index=True, width="stretch")

with st.expander("Model settings (edit config.json to change)"):
    st.json(solver.load(solver.ROOT / "config.json"))

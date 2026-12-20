"""Milestone 19 part A: one paste round per company. Each box that makes a file for the user's AI chat also lists
its task here (ai_task); the "One AI file" box puts every open task in one file and fills every box from one pasted
reply, then each box checks its answer exactly as if it had been pasted there. The per-box routes stay.

Runs inside app.py's page (app.py lists the files in the order they run): every file uses the names the
files before it set up, as when everything was one file."""
from __future__ import annotations


READ_KINDS = ("Document", "10-K segments", "Guidance", "Competitor KPIs")      # the documents step's box
WRITE_KINDS = ("Credit story", "Slides")                                         # the slides and story box


def ai_task(task, fill) -> None:
    """List an open task for the One AI file box. fill(answer) puts the answer in the task's own box and checks it.
    The boxes are drawn after the sidebar, so the box also shows the tasks listed on the run before."""
    ss.setdefault("ai_tasks", {})[task.key] = (task, fill)


def open_tasks(kinds: tuple) -> list:
    """[(Task, fill)] listed on this run or the one before, the ones listed now winning."""
    got = {**ss.get("ai_tasks_before", {}), **ss.get("ai_tasks", {})}
    return [v for v in got.values() if v[0].kind in kinds]


def fill_from_reply(kinds: tuple, key: str) -> None:
    """The Fill button: split the pasted reply and hand each answer to its box."""
    items = open_tasks(kinds)
    tasks = [t for t, _ in items]
    got = one_file.split_reply(ss.get(key, ""), one_file.all_keys(tasks))
    for t, fill in items:
        mine = {k: v for k, v in got.items() if k in one_file.all_keys([t])}
        if mine:
            try:
                fill(mine)
            except Exception as e:                       # noqa: BLE001  (one box failing leaves the others filled)
                ss.setdefault("one_file_problems", []).append(f"{t.label}: {plain_reason(e)}")
    ss[key + "_marks"] = one_file.checklist(tasks, got)


def one_file_box(kinds: tuple = READ_KINDS, key: str = "one_file", where=st) -> None:
    """The One AI file box: one file (or as few parts as fit) for every open task, one paste box for the reply."""
    items = open_tasks(kinds)
    if not items:
        return
    tasks = [t for t, _ in items]
    with where.expander(f"One AI file for everything left ({len(tasks)} file{'s' if len(tasks) != 1 else ''})",
                        expanded=False):
        st.caption("Instead of one trip to your AI chat per box: one file asks for everything still open, and one "
                   "pasted reply fills every box. Each answer is checked exactly as in its own box, which stays below "
                   "for redoing one piece.")
        st.markdown("\n".join(f"- {esc(t.kind)}: {esc(t.label)}" for t in tasks))
        ps = one_file.parts(tasks)
        if len(ps) > 1:
            st.caption(f"Too long for one chat, so it comes in {len(ps)} parts: one chat each.")
        for i, part in enumerate(ps, 1):
            st.download_button(f"Download the file" + (f" (part {i} of {len(ps)})" if len(ps) > 1 else ""),
                               one_file.combined(part, i, len(ps)), key=f"{key}_dl_{i}", mime="text/plain",
                               file_name=f"credit_wizard_one_file{'_part' + str(i) if len(ps) > 1 else ''}.txt")
        st.markdown("**The message to send with it**")
        st.code(one_file.MESSAGE, language=None, wrap_lines=True)
        st.caption("If the AI stops before the end, write: next. Paste every reply below, one after another.")
        st.text_area("Paste the AI's whole reply here", key=key, height=120,
                     placeholder=one_file.start(tasks[0].answers[0][0] if tasks[0].answers else tasks[0].key))
        st.button("Fill the boxes", key=f"{key}_fill", on_click=fill_from_reply, args=(kinds, key),
                  disabled=not (ss.get(key) or "").strip())
        marks = ss.get(key + "_marks")
        if marks:
            st.markdown("\n".join(f"- {'✅' if ok else '⚠️'} {esc(kind)}: {esc(label)}"
                                  + ("" if ok else " (missing: use its own box, or ask the AI again)")
                                  for label, kind, ok in marks))
        for p in ss.pop("one_file_problems", []):
            st.warning(md(p))

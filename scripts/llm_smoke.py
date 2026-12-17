"""End-to-end Streamlit test requiring the real loopback model."""
import json
from streamlit.testing.v1 import AppTest

app = AppTest.from_file("app.py").run(timeout=30)
afternoon = "週五 12:00–18:00"
full_day = "週五 00:00–24:00"
cases = [
    (None, 18, afternoon),
    ("這學期我想修二十個學分，禮拜五下午要打工，幫我排課", 20, afternoon),
    ("改成十六學分", 16, afternoon),
    ("規劃 20 學分，避開週五", 20, full_day),
    ("20學分，禮拜五不要排課", 20, full_day),
    ("改成16學分", 16, full_day),
    ("規劃二十學分，避開週五下午", 20, afternoon),
    ("避開週五", 20, full_day),
]
def record(q, r):
    print(json.dumps(dict(input=q, message=r["message"], language=r["language"],
                          advice=r.get("advice"), preferences=r["preferences"],
                          schedule=r.get("schedule"), replans=r["replans"]), ensure_ascii=False, default=str), flush=True)
    assert r["language"]["mode"] == "local" and r["llm_calls"] == 2
    a, b = r["language"]["receipts"]
    assert a["phase"] == "route" and b["phase"] == "review"
    assert a["response_id"] != b["response_id"] and b["output"]["tool"] == r["advice"]["tool"]


for q, credits, blocked in cases:
    if q:
        app.text_area[0].set_value(q)
    app.button[0].click().run(timeout=60)
    assert not app.exception
    r = app.session_state["result"]
    record(q or app.text_area[0].value, r)
    assert r["schedule"]["feasible"] and r["schedule"]["credits"] == credits
    assert r["preferences"]["blocked"] == [blocked]
    if blocked == full_day:
        assert all(m["day"] != 5 for c in r["schedule"]["classes"] for m in c["meetings"])
next(x for x in app.number_input if x.label == "目標學分").set_value(20)
next(x for x in app.multiselect if x.label == "保留班別").set_value(["U3270"])
next(x for x in app.multiselect if x.label == "避開時段").set_value(["週五下午"])
app.button[1].click().run(timeout=65)
assert not app.exception
r = app.session_state["result"]
record(app.session_state["form_query"], r)
assert r["schedule"]["feasible"] and r["schedule"]["credits"] == 20
assert r["preferences"]["blocked"] == [afternoon]
assert "U3270" in {c["section_id"] for c in r["schedule"]["classes"]}
assert any(t.get("source") == "form" for t in r["trace"] if t["event"] == "llm_call")

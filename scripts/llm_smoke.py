"""End-to-end Streamlit test requiring the real loopback model."""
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
for q, credits, blocked in cases:
    if q:
        app.text_area[0].set_value(q)
    app.button[0].click().run(timeout=60)
    assert not app.exception
    r = app.session_state["result"]
    print(r["message"], r.get("language"), r["preferences"], flush=True)
    assert r["language"]["mode"] == "local" and r["llm_calls"] == 1
    assert r["schedule"]["feasible"] and r["schedule"]["credits"] == credits
    assert r["preferences"]["blocked"] == [blocked]
    if blocked == full_day:
        assert all(m["day"] != 5 for c in r["schedule"]["classes"] for m in c["meetings"])
print(f"PASS {len(cases)} live Streamlit turns")

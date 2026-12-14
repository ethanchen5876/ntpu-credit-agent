"""End-to-end Streamlit test requiring the real loopback model."""
from streamlit.testing.v1 import AppTest

app = AppTest.from_file("app.py").run(timeout=30)
for q, credits in [(None, 18), ("這學期我想修二十個學分，禮拜五下午要打工，幫我排課", 20),
                   ("改成十六學分", 16)]:
    if q:
        app.text_area[0].set_value(q)
    app.button[0].click().run(timeout=60)
    assert not app.exception
    r = app.session_state["result"]
    print(r["message"], r.get("language"), r["preferences"], flush=True)
    assert r["language"]["mode"] == "local" and r["llm_calls"] == 1
    assert r["schedule"]["feasible"] and r["schedule"]["credits"] == credits
    assert r["preferences"]["blocked"] == ["週五 12:00–18:00"]
print("PASS 3 live Streamlit turns")

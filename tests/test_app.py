from pathlib import Path

from streamlit.testing.v1 import AppTest


def select_button(app, label):
    return next(b for b in app.button if b.label == label)


def test_viva_workflow():
    ui = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py", default_timeout=45).run()
    assert not ui.exception
    select_button(ui, "Launch Scenario Lab").click().run()
    assert not ui.exception and ui.main.title[0].value == "Scenario Lab"
    select_button(ui, "Run scenario").click().run()
    assert not ui.exception
    select_button(ui, "B · Festival disruption").click().run()
    assert not ui.exception and ui.main.title[0].value == "Route Intelligence"
    assert len(ui.get("plotly_chart")) >= 6
    ui.selectbox[0].select("Free-flow reference").run()
    assert not ui.exception and any("Traversal stops" in w.value for w in ui.warning)
    assert len(ui.get("download_button")) == 3
    ui.radio[0].set_value("Charging Network").run()
    assert not ui.exception and any(w.label == "Map provider" for w in ui.selectbox)
    ui.radio[0].set_value("Command Center").run()
    select_button(ui, "D · Battery emergency").click().run()
    assert not ui.exception and ui.error[0].value == "NO SAFE ROUTE AVAILABLE"
    ui.radio[0].set_value("Research and Experiments").run()
    select_button(ui, "Quick demo · 40 evaluations").click().run()
    assert not ui.exception and len(ui.get("download_button")) == 4
    ui.radio[0].set_value("Command Center").run()
    select_button(ui, "E · 12 km engineering example").click().run()
    assert not ui.exception
    before = ui.metric[-1].value
    ui.toggle[0].set_value(False).run()
    assert not ui.exception and ui.metric[-1].value != before


def test_external_failure_uses_offline_graph(monkeypatch):
    import requests
    from components import lab

    def fail():
        raise requests.Timeout()

    monkeypatch.setattr(lab, "osm", fail)
    ui = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py", default_timeout=45).run()
    select_button(ui, "Launch Scenario Lab").click().run()
    ui.selectbox[0].select("Offline demonstration").run()
    select_button(ui, "Run scenario").click().run()
    ui.selectbox[0].select("OpenStreetMap").run()
    select_button(ui, "Run scenario").click().run()
    assert not ui.exception
    assert "offline demonstration is active" in ui.info[0].value


def test_google_with_no_key_keeps_openstreetmap(monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    ui = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py", default_timeout=45).run()
    ui.selectbox[0].select("Google Satellite").run()
    assert not ui.exception
    assert "Showing the OpenStreetMap interface" in ui.info[0].value

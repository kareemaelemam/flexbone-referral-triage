from pathlib import Path

import pytest

from streamlit.testing.v1 import AppTest


ROOT = Path(__file__).resolve().parents[1]


def test_streamlit_empty_workflow():
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    assert not app.exception
    assert any("PROTOTYPE" in warning.value for warning in app.warning)


def test_streamlit_sample_workflow():
    from pdf_reader import read_packet
    packets = [p.name for p in sorted(ROOT.glob("*.pdf")) if read_packet(p.read_bytes(), p.name).identity.name]
    if not packets:
        pytest.skip("Authorized sample packets must be added locally; they are not distributed.")
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.sidebar.radio[0].set_value("Local sample PDFs").run()
    assert not app.exception
    app.multiselect[0].set_value(packets).run()
    assert not app.exception
    for name in packets:
        app.selectbox[0].set_value(name).run()
        assert not app.exception, name
        assert len(app.tabs) == 3
        assert app.metric[0].value != "Undetermined"
        page = app.selectbox(key="source_page")
        page.set_value(page.options[-1]).run()
        assert not app.exception

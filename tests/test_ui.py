"""Interface tests, driven through the real widgets (offscreen)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from helpers import FAKE_KEY, FakeOpenRouter, skill_spec  # noqa: E402
from PySide6.QtCore import QPoint, Qt, QThreadPool  # noqa: E402
from PySide6.QtGui import QColor, QFontDatabase  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTabWidget,
    QTextEdit,
)
from test_engines import make_documents, program  # noqa: E402
from titan.kernel import Kernel  # noqa: E402
from titan_desktop import theme  # noqa: E402
from titan_desktop.pages import GROUPS  # noqa: E402
from titan_desktop.widgets import Chart, Table, when  # noqa: E402
from titan_desktop.window import MainWindow  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TITLES = [c.title for _, cs in GROUPS for c in cs]
EXPECTED = ["Overview", "Command Center", "AI Agents", "Competition Arena", "Mission Center", "Learning Center", "Skill Factory", "Business Intelligence", "Execution Center", "Research Lab", "Document Analyzer",
            "Memory Center", "Brain Center", "Cloud Center", "Evolution Center", "Finance Center", "Activity Center", "QA & Diagnostics", "Settings"]


@pytest.fixture(scope="session")
def app():
    a = QApplication.instance() or QApplication([])
    a.setStyleSheet(theme.QSS)
    return a


class Dialogs:
    """Replaces native dialogs; records the confirmations asked."""

    def __init__(self, win, tmp):
        self.confirms, self.answer, self.file, self.files, self.folder, self.save, self.opened, self.said = [], True, "", [], "", "", [], []
        win.confirm = lambda t: self.confirms.append(t) or self.answer
        win.pick_file = lambda *a: self.file
        win.pick_files = lambda *a: self.files
        win.pick_folder = lambda *a: self.folder
        win.pick_save = lambda *a: self.save
        win.open_path = self.opened.append
        win.speaker.say = lambda t, r=0: self.said.append(t)
        win.speaker.set_locale = win.speaker.set_voice = lambda n: None


@pytest.fixture
def ui(app, tmp_path):
    fake = FakeOpenRouter(lambda m, mod: json.dumps({"final": "réponse simulée"}))
    k = Kernel(tmp_path / "home", api_transport=fake.transport, sleep=lambda s: None)
    k.settings.set("animations", False)
    k.first_run()
    win = MainWindow(k)
    win.show()
    win.d, win.fake = Dialogs(win, tmp_path), fake
    yield win
    settle(win)
    win.close()
    win.deleteLater()
    app.processEvents()
    k.close()


def settle(win, timeout=40):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QApplication.processEvents()
        if not win._busy and not QThreadPool.globalInstance().activeThreadCount() and win.k.missions.wait_idle(0.01):
            for _ in range(4):
                QApplication.processEvents()
            return
        time.sleep(0.01)
    raise AssertionError("background work did not finish")


def click(win, page, text):
    b = [x for x in page.findChildren(QPushButton) if x.text() == text]
    assert len(b) == 1, (text, [x.text() for x in page.findChildren(QPushButton)])
    win.last_toast = ""
    b[0].click()
    settle(win)
    return win.last_toast


def pick(table, row=0):
    table.selectRow(row)
    QApplication.processEvents()


# ------------------------------------------------------------------ structure
@pytest.mark.critical
def test_nineteen_pages_exist_and_open(ui):
    assert sorted(TITLES) == sorted(EXPECTED) and len(TITLES) == 19
    for t in TITLES:
        ui.last_toast = ""
        p = ui.go(t)
        assert ui.current() is p and ui.nav[t].isChecked() and not ui.last_toast.startswith("error"), (t, ui.last_toast)


def test_palette_is_the_specified_one():
    assert (theme.BG, theme.SURFACE, theme.SECONDARY, theme.GOLD, theme.JADE, theme.EMERALD, theme.CLOUD, theme.TEXT) == ("#090B0F", "#11151C", "#171D26", "#D4AF72", "#00A884", "#00D6A0", "#163A5F", "#F1F3F5")


@pytest.mark.critical
@pytest.mark.timeout(400)
@pytest.mark.parametrize("title", EXPECTED)
def test_every_button_does_something(ui, title, monkeypatch, tmp_path):
    """Each button must answer visibly: message, new content or new state. None may be decorative or crash."""
    monkeypatch.setattr(ui.k.voice, "download", lambda *a: None)
    page = ui.go(title)
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: errors.append(a))
    names = [b.text() for b in page.findChildren(QPushButton)]
    dead = []
    for i in range(len(names)):
        buttons = page.findChildren(QPushButton)
        b = buttons[i]
        assert b.accessibleName() and b.text().strip(), "button without a name"
        if not b.isEnabled():
            assert title == "Overview", f"{b.text()} disabled"  # approval buttons, enabled when there is something to approve
            continue
        before = snapshot(page)
        ui.last_toast = ""
        b.click()
        settle(ui)
        if not ui.last_toast and snapshot(page) == before:
            dead.append(b.text())
    ui.stop_api_server()
    assert not dead and not errors, (dead, errors)


def snapshot(page):
    s = [w.text() for w in page.findChildren(QLabel)] + [w.toPlainText() for w in page.findChildren(QTextEdit)] + [w.toPlainText() for w in page.findChildren(QPlainTextEdit)] + [w.text() for w in page.findChildren(QPushButton)]
    for t in page.findChildren(QTableWidget):
        s += [t.item(r, c).text() for r in range(t.rowCount()) for c in range(t.columnCount()) if t.item(r, c)]
    return s


def test_every_input_has_an_accessible_name(ui):
    for t in TITLES:
        p = ui.go(t)
        for cls in (QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox):
            for w in p.findChildren(cls):
                if w.objectName().startswith("qt_"):
                    continue
                assert w.accessibleName(), (t, cls.__name__, w.objectName())
        for w in p.findChildren(QCheckBox):
            assert w.text()


def test_layout_is_measured_with_real_fonts(ui):
    families = QFontDatabase.families()
    assert families
    if os.name == "nt":
        assert "Segoe UI" in families
    m = ui.btn_approvals.fontMetrics()
    assert m.horizontalAdvance("iiii") < m.horizontalAdvance("MMMM")  # missing fonts draw identical boxes


@pytest.mark.parametrize("size", [(1320, 840), (1024, 700), (780, 560)])
def test_responsive_no_clipped_button(ui, size):
    ui.resize(*size)
    for t in TITLES:
        p = ui.go(t)
        tabs = p.findChildren(QTabWidget)
        for i in range(tabs[0].count() if tabs else 1):
            if tabs:
                tabs[0].setCurrentIndex(i)
            for _ in range(5):
                QApplication.processEvents()
            for b in p.findChildren(QPushButton):
                if b.isVisible():
                    need = b.fontMetrics().horizontalAdvance(b.text())
                    right = b.mapTo(p.widget(), QPoint(b.width(), 0)).x()
                    assert b.width() >= need and right <= p.widget().width() + 1, (t, b.text(), b.width(), need, right, p.widget().width())
            assert p.widget().width() <= p.viewport().width() + 1, (t, p.widget().width(), p.viewport().width())
    for b in (ui.btn_stop, ui.btn_approvals):
        assert b.width() >= b.fontMetrics().horizontalAdvance(b.text())


def test_contrast_of_text_colours():
    def lum(c):
        v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in QColor(c).getRgbF()[:3]]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]

    def ratio(a, b):
        hi, lo = sorted((lum(a), lum(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)
    for fg in (theme.TEXT, theme.MUTED, theme.GOLD, theme.EMERALD, theme.WARNING, theme.DANGER):
        for bg in (theme.BG, theme.SURFACE):
            assert ratio(fg, bg) >= 4.5, (fg, bg)
    assert ratio("#04120E", theme.JADE) >= 4.5


@pytest.mark.parametrize("kind", ["bar", "line"])
def test_charts_really_paint_their_marks(app, kind):
    c = Chart(kind)
    c.resize(600, 220)
    assert c.empty
    c.data(["a", "b", "c"], [("X", [10, 20, 30]), ("Y", [5, -5, 8])])
    img = c.grab().toImage()
    count = {s: sum(img.pixelColor(x, y).name().upper() == s for x in range(0, img.width(), 2) for y in range(0, img.height(), 2)) for s in theme.SERIES[:2]}
    assert all(n > (300 if kind == "bar" else 30) for n in count.values()), count  # an unfilled bar paints only its cap
    QTest.mouseMove(c, QPoint(300, 100))
    c._hover = 1
    assert c.grab().toImage() != img and "X : a 10" in c.accessibleDescription()
    c.data([], [])
    c.grab()
    assert [Chart.nice(v) for v in (0, 0.03, 1, 7, 12, 999, 1300)] == [1.0, pytest.approx(0.04), 1, 10, 20, 1000, 2000]


def test_table_selection_survives_refresh(app):
    t = Table(["a"])
    t.fill([("x",), ("y",)], ["kx", "ky"])
    t.selectRow(1)
    t.fill([("z",), ("y",)], ["kz", "ky"])
    assert t.key() == "ky"
    t.fill([], [])
    assert t.key() is None and when(None) == "—"


# ------------------------------------------------------------------ functional scenarios
@pytest.mark.critical
def test_scenario_command_center_local_answer(ui):
    p = ui.go("Command Center")
    assert click(ui, p, "Envoyer").startswith("error")
    p.input.setPlainText("Calcule la moyenne de la liste [10, 20, 60]")
    click(ui, p, "Envoyer")
    assert "mean : 30" in p.answer.toPlainText() and "INTERNAL" in p.meta.text() and p.trace.rowCount() == 10 and not ui.fake.calls
    click(ui, p, "Lire la réponse")
    assert "30" in ui.d.said[0]
    assert p.history.rowCount() == 1


@pytest.mark.critical
def test_scenario_configure_openrouter_and_unknown_task(ui):
    p = ui.go("Command Center")
    p.input.setPlainText("Écris un poème sur la mer")
    click(ui, p, "Envoyer")
    assert "En attente d'OpenRouter" in p.answer.toPlainText()
    s = ui.go("Settings")
    assert click(ui, s, "Enregistrer la clé").startswith("error")
    s.key.setText(FAKE_KEY)
    assert "chiffrée" in click(ui, s, "Enregistrer la clé") and s.key.text() == ""
    assert FAKE_KEY not in str(snapshot(s))
    assert "acceptée" in click(ui, s, "Vérifier la connexion")
    assert "2 gratuits" in click(ui, s, "Actualiser le catalogue")
    p = ui.go("Command Center")
    click(ui, p, "Envoyer")
    assert "réponse simulée" in p.answer.toPlainText() and "non vérifié" in p.meta.text()
    a = ui.go("Activity Center")
    assert a.calls.rowCount() == 1 and "aucune compétence" in a.calls.item(0, 3).text()


@pytest.mark.critical
def test_scenario_mission_create_pause_resume_report(ui):
    p = ui.go("Mission Center")
    assert click(ui, p, "Créer et démarrer").startswith("error")
    p.goal.setPlainText("Calcule la moyenne de la liste [1, 2, 3] puis calcule la marge commerciale pour un coût de 60 et un prix de 100")
    click(ui, p, "Créer et démarrer")
    p.refresh()
    pick(p.table)
    assert p.table.item(0, 2).text() == "COMPLETED" and p.subs.rowCount() == 2 and "VÉRIFIÉ" in p.view.toPlainText() and p.logs.rowCount() > 8
    assert "déjà terminée" in click(ui, p, "Pause")
    assert "Rapport créé" in click(ui, p, "Créer un rapport")
    p.goal.setPlainText("Écris un poème sur la mer")
    click(ui, p, "Créer et démarrer")
    p.refresh()
    p.table.clearSelection()
    pick(p.table, 0)
    assert p.table.item(0, 2).text() == "WAITING_API"
    assert "pause" in click(ui, p, "Pause")
    assert "reprise" in click(ui, p, "Démarrer / reprendre")
    assert "annulée" in click(ui, p, "Annuler")


@pytest.mark.critical
def test_scenario_emergency_stop_button(ui):
    ui.btn_stop.click()
    assert ui.k.stopped and "ARRÊT" in ui.status_mode.text() and ui.btn_reset.isVisibleTo(ui) and not ui.btn_stop.isVisibleTo(ui)
    p = ui.go("Mission Center")
    p.goal.setPlainText("bonjour à tous")
    assert "Arrêt d'urgence actif" in click(ui, p, "Créer et démarrer")
    ui.btn_reset.click()
    assert not ui.k.stopped
    QTest.keyClick(ui, Qt.Key.Key_X, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)


@pytest.mark.critical
def test_scenario_agent_permissions_need_confirmation(ui):
    p = ui.go("AI Agents")
    pick(p.table, 2)
    from titan.security.permissions import Permission
    p.perms[Permission.EXECUTE].setChecked(True)
    ui.d.answer = False
    assert "inchangées" in click(ui, p, "Appliquer les permissions")
    assert Permission.EXECUTE not in ui.k.permissions.granted("titan-three")
    ui.d.answer = True
    click(ui, p, "Appliquer les permissions")
    assert Permission.EXECUTE in ui.k.permissions.granted("titan-three") and len(ui.d.confirms) == 2
    p.n_name.setText("Juriste")
    assert "Agent créé" in click(ui, p, "Créer l'agent")
    p.refresh()
    pick(p.table, 3)
    p.f_inst.setPlainText("Sois précis")
    click(ui, p, "Enregistrer le profil")
    assert ui.k.agents.get("juriste")["instructions"] == "Sois précis"
    assert "conservé" in click(ui, p, "Supprimer l'agent")


@pytest.mark.critical
def test_scenario_approval_in_overview(ui):
    from titan.security.permissions import ApprovalRequired, Context, Permission
    ui.k.permissions.set_grants(ui.authority(), "titan-one", {Permission.FINANCIAL_ACTION})
    with pytest.raises(ApprovalRequired):
        ui.k.permissions.check(Context("titan-one"), Permission.FINANCIAL_ACTION, "payment", "10 EUR")
    ui.update_status()
    assert ui.btn_approvals.text() == "Confirmations (1)"
    p = ui.go("Overview")
    pick(p.approvals)
    assert "refusée" in click(ui, p, "Refuser")
    assert ui.k.permissions.pending() == []


@pytest.mark.critical
def test_scenario_skill_create_test_run_share(ui):
    p = ui.go("Skill Factory")
    p.agent.setCurrentIndex(1)
    p.spec.setPlainText(json.dumps(skill_spec()))
    click(ui, p, "Créer et tester")
    assert "VALIDATED" in p.view.toPlainText()
    n = next(r for r in range(p.table.rowCount()) if p.table.item(r, 0).text().startswith("Conversion"))
    pick(p.table, n)
    click(ui, p, "Tester")
    assert "2/2" in p.view.toPlainText()
    p.params.setText('{"km": 10}')
    click(ui, p, "Exécuter")
    assert "6.2137" in p.view.toPlainText()
    p.params.setText("[]")
    assert click(ui, p, "Exécuter").startswith("error")
    assert "provenance" in click(ui, p, "Partager")
    p.spec.setPlainText(json.dumps(skill_spec(script="import socket\ndef run(p): return 1")))
    assert "refusé" in click(ui, p, "Créer et tester")
    p.spec.setPlainText("{oops")
    assert "JSON invalide" in click(ui, p, "Créer et tester")


def test_scenario_brain_learning_verification(ui, tmp_path):
    p = ui.go("Learning Center")
    p.t_title.setText("Batteries")
    p.t_text.setPlainText("Les batteries au lithium stockent l'énergie solaire produite le jour. Leur recyclage progresse chaque année en Europe.")
    click(ui, p, "Enregistrer le texte")
    assert "NON VÉRIFIÉ" in p.result.toPlainText()
    p.refresh()
    pick(p.table)
    assert "preuve" in click(ui, p, "Vérifier (par vous)")
    p.proof.setText("vérifié dans le rapport")
    assert "vérifiée" in click(ui, p, "Vérifier (par vous)")
    b = ui.go("Brain Center")
    assert b.stats[0].text == "2"
    b.q.setText("recyclage")
    assert b.kn.rowCount() >= 1
    ui.d.save = str(tmp_path / "brain.json")
    assert "exporté" in click(ui, b, "Exporter en JSON") and json.loads((tmp_path / "brain.json").read_text(encoding="utf-8"))["knowledge"]
    b.q.setText("")
    v = next(r for r in range(b.kn.rowCount()) if b.kn.item(r, 1).text() == "VERIFIED")
    pick(b.kn, v)
    assert "provenance" in click(ui, b, "Partager la connaissance")
    ui.d.file = str(make_documents(tmp_path)["pdf"])
    p = ui.go("Learning Center")
    click(ui, p, "Importer un fichier")
    assert "a.pdf" in p.result.toPlainText()


def test_scenario_documents(ui, tmp_path):
    (tmp_path / "x.txt").write_text("Le site emploie 120 salariés à Lyon.", encoding="utf-8")
    (tmp_path / "y.txt").write_text("Le site emploie 95 salariés à Lyon.", encoding="utf-8")
    (tmp_path / "bad.pdf").write_bytes(b"nope")
    p = ui.go("Document Analyzer")
    assert click(ui, p, "Analyser").startswith("error")
    ui.d.files = [str(tmp_path / n) for n in ("x.txt", "y.txt", "bad.pdf")]
    assert "bad.pdf" in click(ui, p, "Ajouter des documents") and p.table.rowCount() == 2
    click(ui, p, "Contradictions")
    assert "120 / 95" in p.view.toPlainText()
    p.q.setText("Combien de salariés emploie le site ?")
    click(ui, p, "Répondre")
    assert "120" in p.view.toPlainText()
    click(ui, p, "Comparer les deux premiers")
    assert "Similarité" in p.view.toPlainText()


def test_scenario_execution_center_files(ui, tmp_path):
    zone = tmp_path / "zone"
    zone.mkdir()
    (zone / "a.pdf").write_text("x")
    (zone / "p.py").write_text("print(6*7)")
    p = ui.go("Execution Center")
    ui.d.folder = str(Path.home())
    assert click(ui, p, "Autoriser un dossier").startswith("error")
    ui.d.folder = str(zone)
    assert "autorisé" in click(ui, p, "Autoriser un dossier")
    p.path.setText(str(zone))
    click(ui, p, "Lister")
    assert p.listing.rowCount() == 2
    click(ui, p, "Prévisualiser")
    assert p.plan.rowCount() == 2 and (zone / "a.pdf").exists()
    click(ui, p, "Appliquer")
    assert (zone / "Documents" / "a.pdf").exists()
    click(ui, p, "Annuler le classement")
    assert (zone / "a.pdf").exists()
    p.path.setText(str(zone / "p.py"))
    click(ui, p, "Exécuter (Python)")
    assert p.content.toPlainText() == "42"
    click(ui, p, "Mettre à la corbeille")
    assert not (zone / "p.py").exists()
    pick(p.trashed)
    click(ui, p, "Restaurer l'élément")
    assert (zone / "p.py").exists()
    p.path.setText("/etc/hosts")
    assert click(ui, p, "Lire").startswith("error")
    d = ui.go("Document Analyzer")
    assert "indexed" in click(ui, d, "Indexer")


@pytest.mark.simulated
def test_scenario_develop_project(ui):
    ui.k.api.set_key(FAKE_KEY)
    ui.fake.replies = [program()]
    p = ui.go("Execution Center")
    p.goal.setPlainText("Convertir des kilomètres en miles")
    assert "VALIDATED" in click(ui, p, "Développer (BUILD → TEST → FIX)")
    p.refresh()
    pick(p.projects)
    click(ui, p, "Rejouer les tests")
    assert "OK" in p.out.toPlainText()
    assert "Archive" in click(ui, p, "Empaqueter en ZIP")


def test_scenario_business_finance_memory_reports(ui, tmp_path):
    p = ui.go("Business Intelligence")
    click(ui, p, "Calculer")
    assert "600" in p.econ.toPlainText() and not p.chart.empty
    p.nums["price"].setValue(0)
    assert click(ui, p, "Calculer").startswith("error")
    p.topic.setText("boulangerie")
    click(ui, p, "Générer l'étude")
    assert "DONNÉE MANQUANTE" in p.view.toPlainText()
    p.comp.setPlainText("A ; 10 ; site ; qualité=4\nB ; 20")
    click(ui, p, "Comparer")
    assert p.grid.rowCount() == 2
    f = ui.go("Finance Center")
    assert click(ui, f, "Ajouter l'écriture").startswith("error")
    f.cat.setText("Vente")
    f.amount.setValue(1234.5)
    click(ui, f, "Ajouter l'écriture")
    assert f.stats[0].text.replace(" ", " ") == "1 234,50" and not f.chart.empty
    m = ui.go("Memory Center")
    m.t.setText("Projet")
    m.c.setPlainText("thème sombre")
    click(ui, m, "Ajouter")
    m.q.setText("sombre")
    assert m.table.rowCount() == 1
    ui.d.save = str(tmp_path / "m.json")
    click(ui, m, "Exporter")
    ui.d.answer = False
    assert "annulé" in click(ui, m, "Tout effacer")
    ui.d.answer = True
    click(ui, m, "Tout effacer")
    ui.d.file = str(tmp_path / "m.json")
    assert "restauré" in click(ui, m, "Restaurer un export")
    a = ui.go("Activity Center")
    click(ui, a, "Générer le rapport")
    pick(a.reports)
    assert "Rapport quotidien" in a.view.toPlainText()
    a.fmt.setCurrentIndex(1)
    assert "Exporté" in click(ui, a, "Exporter le rapport") and list(ui.k.paths.reports.glob("*.html"))


def test_scenario_arena(ui):
    ui.k.api.set_key(FAKE_KEY)
    p = ui.go("Competition Arena")
    p.goal.setPlainText("bonjour")
    assert "simple" in click(ui, p, "Lancer la confrontation")
    p.goal.setPlainText("Calcule la moyenne de la liste [1, 2, 3]")
    p.force.setChecked(True)
    click(ui, p, "Lancer la confrontation")
    assert "titan-two" in p.view.toPlainText() and p.scores.rowCount() == 3


def test_scenario_automation(ui):
    p = ui.go("Mission Center")
    p.a_name.setText("Sauvegarde")
    p.a_act.setCurrentIndex(1)
    p.a_val.setText("abc")
    assert click(ui, p, "Créer l'automatisation").startswith("error")
    p.a_val.setText("30")
    assert "créée" in click(ui, p, "Créer l'automatisation")
    pick(p.a_table)
    assert "exécutée" in click(ui, p, "Exécuter maintenant") and p.a_logs.item(0, 2).text() == "OK"
    click(ui, p, "Activer / désactiver")
    assert p.a_table.item(0, 3).text() == "non"
    click(ui, p, "Supprimer l'automatisation")
    assert p.a_table.rowCount() == 0


@pytest.mark.critical
def test_scenario_diagnostic_page(ui):
    p = ui.go("QA & Diagnostics")
    click(ui, p, "Lancer le diagnostic complet")
    assert p.table.rowCount() == len(ui.k.diagnostics.checks()) and "0 échoués" in p.sumup.text()


def test_scenario_settings_persist_and_background_events_keep_edits(ui):
    p = ui.go("Settings")
    p.calls.setValue(7)
    ui.k.bus.publish("mission.updated", mission_id="x")
    QTest.qWait(400)
    assert p.calls.value() == 7
    click(ui, p, "Enregistrer les réglages")
    assert ui.k.settings.get("daily_call_limit") == 7
    p.checks["offline_mode"].setChecked(True)
    click(ui, p, "Enregistrer les réglages")
    assert ui.status_mode.text() == "Hors ligne"


def test_scenario_local_api_toggle(ui):
    import httpx
    p = ui.go("Settings")
    click(ui, p, "Démarrer l'API locale")
    for _ in range(100):
        try:
            assert httpx.get("http://127.0.0.1:8765/health").json()["status"] == "ok"
            break
        except httpx.ConnectError:
            time.sleep(0.05)
    click(ui, p, "Arrêter l'API locale")
    assert ui.api_server is None


def test_errors_are_shown_not_raised(ui):
    p = ui.go("Cloud Center")
    p.url.setText("http://pirate.example")
    p.token.setText("x" * 30)
    assert "https" in click(ui, p, "Enregistrer le serveur")
    assert "non configuré" in click(ui, p, "Synchroniser")


def test_microphone_is_off_by_default(ui):
    for t in TITLES:
        ui.go(t)
    assert not ui.recorder.active


@pytest.mark.critical
def test_real_application_process_smoke(tmp_path):
    """The real entry point: start, visit every page, use an agent, diagnose, quit; twice, on the same data."""
    for n in range(2):
        out = tmp_path / f"s{n}.json"
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": os.pathsep.join([str(ROOT / "intelligence-python"), str(ROOT / "desktop")])}
        p = subprocess.run([sys.executable, "-m", "titan_desktop", "--home", str(tmp_path / "h"), "--smoke", str(out)], env=env, timeout=120, capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert p.returncode == 0, p.stderr[-2000:]
        d = json.loads(out.read_text(encoding="utf-8"))
        assert d["errors"] == [] and len(d["pages_ms"]) == 19
    (ROOT / "test-output").mkdir(exist_ok=True)
    (ROOT / "test-output" / "smoke.json").write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")

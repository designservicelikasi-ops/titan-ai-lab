"""Learning Center, Skill Factory, Memory, Brain, Evolution, Research Lab, Document Analyzer."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget
from titan.documents import extract
from titan.memory.store import KINDS
from titan.security.permissions import Context
from titan.utils import loads

from ..widgets import Card, Chart, Page, Stat, Table, Viewer, area, button, combo, field, label, row, when

TEMPLATE = {"name": "Double d'un nombre", "category": "python", "description": "Multiplie un nombre par deux.", "triggers": ["double de", "calcule le double"], "params": {"n": {"type": "number", "required": True}},
            "script": "def run(p):\n    return {'double': p['n'] * 2}\n", "tests": [{"params": {"n": 2}, "expect": {"double": 4}}, {"params": {"n": -1.5}, "expect": {"double": -3}}], "examples": [{"request": "calcule le double de 4", "params": {"n": 4}}]}


def tab(tabs: QTabWidget, title: str, *cards: QWidget) -> None:
    w, v = QWidget(), QVBoxLayout()
    w.setLayout(v)
    for c in cards:
        v.addWidget(c)
    v.addStretch(1)
    tabs.addTab(w, title)


class AgentPage(Page):
    """A page about one agent's brain."""

    def agent_row(self) -> None:
        self.agent = combo(self.agents(), "Agent")
        self.agent.currentIndexChanged.connect(lambda *_: self.refresh())
        self.add(row(label("Agent", "muted", False), self.agent, None))

    @property
    def brain(self):
        return self.k.agents.brain(self.agent.currentData())

    def sync_agents(self) -> None:
        self.reload_combo(self.agent, self.agents())

    def others(self) -> list[tuple[str, str]]:
        return [(n, i) for n, i in self.agents() if i != self.agent.currentData()]


class LearningPage(AgentPage):
    title, subtitle = "Learning Center", "Tout ce qui entre est NON VÉRIFIÉ, avec sa source. Seule une preuve en fait un fait."

    def build(self) -> None:
        self.agent_row()
        self.url, self.t_title, self.t_text = field("https://…"), field("Titre"), area("Texte à apprendre", 90)
        self.b_file, self.b_url, self.b_text = button("Importer un fichier", self.by_file), button("Lire cette page", self.by_url), button("Enregistrer le texte", self.by_text, "primary")
        self.add(Card("Sources", row(self.b_file, None), row(self.url, self.b_url), self.t_title, self.t_text, row(self.b_text, None), hint="De courts extraits sont conservés avec leur source, pas une copie de l'œuvre."))
        self.result = Viewer(140)
        self.add(Card("Dernier import", self.result))
        self.table = Table(["Titre", "Domaine", "Statut", "Confiance", "Source"], 260)
        self.table.itemSelectionChanged.connect(self.detail)
        self.view, self.proof = Viewer(110), field("Preuve : comment l'avez-vous vérifié ?")
        self.add(Card("Connaissances", self.table, self.view, self.proof, row(button("Vérifier (par vous)", lambda: self.verify("user"), "primary"), button("Vérifier (2 sources)", lambda: self.verify("cross_source")), button("Contester", self.dispute), button("Supprimer", self.delete, "danger"), None, button("Évaluer l'ensemble", self.evaluate))))

    def ctx(self) -> Context:
        return Context(self.agent.currentData())

    def shown(self, r: dict) -> None:
        self.result.markdown(f"**{r['status']}** — {r['title']}\n\nSource : {r['source']}\n\n" + "\n".join(f"- {s}" for s in r["summary"] or r["warnings"]))

    def by_file(self) -> None:
        p = self.win.pick_file("Document à apprendre")
        if not p:
            return self.win.toast("Aucun fichier choisi")
        c, b = self.ctx(), self.brain
        self.run(self.b_file, lambda: self.k.learning.from_file(c, b, p), self.shown)

    def by_url(self) -> None:
        u, c, b = self.url.text().strip(), self.ctx(), self.brain
        if not u:
            return self.win.toast("Saisissez une adresse", "error")
        self.run(self.b_url, lambda: self.k.learning.from_url(c, b, u), self.shown)

    def by_text(self) -> None:
        self.guard(lambda: self.shown(self.k.learning.from_text(self.ctx(), self.brain, self.t_title.text(), self.t_text.toPlainText())))

    def kid(self) -> str:
        return self.need(self.table.key(), "Sélectionnez une connaissance")

    def verify(self, how: str) -> None:
        self.guard(lambda: self.brain.verify(self.kid(), how, self.need(self.proof.text().strip(), "Indiquez la preuve")), "Connaissance vérifiée")

    def dispute(self) -> None:
        self.guard(lambda: self.brain.set_status(self.kid(), "DISPUTED", self.proof.text().strip() or "contestée par l'utilisateur"), "Connaissance contestée")

    def delete(self) -> None:
        def act():
            i = self.kid()
            if not self.win.confirm("Supprimer cette connaissance ?"):
                raise ValueError("Suppression annulée")
            self.brain.delete_knowledge(i)
        self.guard(act, "Connaissance supprimée")

    def evaluate(self) -> None:
        def act():
            e = self.k.learning.evaluate(self.brain)
            self.result.markdown(f"**{e['total']} connaissances** — " + ", ".join(f"{s} : {n}" for s, n in e["by_status"].items()) + f"\n\nDoublons probables : {len(e['duplicates'])}\n\nContradictions possibles : {len(e['contradictions'])}\n\n" + "\n".join(f"- {c['reason']} : « {c['a']['text']} » / « {c['b']['text']} »" for c in e["contradictions"][:10]))
        self.guard(act, "Évaluation terminée")

    def detail(self) -> None:
        i = self.table.key()
        r = self.brain.db.one("SELECT * FROM knowledge WHERE id=:i", i=i) if i else None
        if r:
            self.view.plain(f"{r['content']}\n\nSource : {r['source']}\nOrigine : {r['origin_agent']}\nVérification : {r['verified_by'] or 'aucune'}")

    def refresh(self) -> None:
        self.sync_agents()
        rows = self.brain.db.query("SELECT * FROM knowledge ORDER BY updated_at DESC, rowid DESC LIMIT 200")
        self.table.fill([(r["title"], r["domain"], r["status"], f"{r['confidence']:.2f}", r["source"]) for r in rows], [r["id"] for r in rows])


class SkillPage(AgentPage):
    title, subtitle = "Skill Factory", "Une compétence n'est utilisable qu'après avoir réussi ses propres tests sur cette machine."

    def build(self) -> None:
        self.agent_row()
        self.table = Table(["Compétence", "Catégorie", "Version", "Statut", "Tests", "Utilisations", "Origine"], 240)
        self.table.itemSelectionChanged.connect(self.detail)
        self.target = combo([], "Partager avec")
        self.b_test = button("Tester", self.test, "primary")
        self.add(Card("Compétences", self.table, row(self.b_test, button("Désactiver", self.disable), button("Supprimer la compétence", self.delete, "danger"), None, label("Partager avec", "muted", False), self.target, button("Partager", self.share))))
        self.params = field('Paramètres JSON, ex. {"numbers": [1, 2, 3]}')
        self.b_run = button("Exécuter", self.execute, "primary")
        self.view = Viewer(220)
        self.add(Card("Détail", row(self.params, self.b_run), self.view))
        self.spec = area("Définition JSON de la compétence", 240)
        self.spec.setPlainText(json.dumps(TEMPLATE, ensure_ascii=False, indent=2))
        self.b_create, self.b_improve, self.b_import = button("Créer et tester", self.create, "primary"), button("Améliorer la sélection", self.improve), button("Importer un dossier", self.import_folder)
        self.add(Card("Créer, améliorer ou importer", self.spec, row(self.b_create, self.b_improve, self.b_import, None), hint="Le code est inspecté avant exécution : réseau, processus et accès système sont refusés. Une amélioration doit conserver tous les tests."))

    def sid(self) -> str:
        return self.need(self.table.key(), "Sélectionnez une compétence")

    def detail(self) -> None:
        s = self.brain.skill(self.table.key()) if self.table.key() else None
        if not s:
            return
        doc = Path(s["path"], "SKILL.md")
        self.view.markdown((doc.read_text(encoding="utf-8") if doc.exists() else "Fichiers absents") + (f"\n\n**Désactivée :** {s['disabled_reason']}" if s["disabled_reason"] else "") + f"\n\nEmpreinte : `{s['checksum'][:16]}`" + (f"\n\nPartagée par {s['shared_by']}, origine {s['origin_agent']}" if s["shared_by"] else ""))

    def test(self) -> None:
        i, b = self.table.key(), self.brain
        if not i:
            return self.win.toast("Sélectionnez une compétence", "error")
        self.run(self.b_test, lambda: self.k.factory.test(b, i), lambda r: self.view.markdown(f"**{r['status']}** — {r['passed']}/{r['total']} tests\n\n" + "\n".join(f"- Cas {d['case']} : {'réussi' if d['passed'] else 'ÉCHEC'} ({d['ms']} ms) {d['error'] or ''}" for d in r["details"]) + (f"\n\n{r['reason']}" if r["reason"] else "")))

    def execute(self) -> None:
        i, b = self.table.key(), self.brain
        if not i:
            return self.win.toast("Sélectionnez une compétence", "error")
        p = loads(self.params.text() or "{}")
        if not isinstance(p, dict):
            return self.win.toast("Paramètres JSON invalides", "error")
        self.run(self.b_run, lambda: self.k.factory.execute(b, i, p), lambda r: self.view.plain(json.dumps(r.result, ensure_ascii=False, indent=2) if r.ok else f"Erreur : {r.error}"))

    def disable(self) -> None:
        self.guard(lambda: self.k.factory.disable(self.brain, self.sid(), "désactivée par l'utilisateur"), "Compétence désactivée")

    def delete(self) -> None:
        def act():
            i = self.sid()
            if not self.win.confirm("Supprimer cette compétence et ses fichiers ?"):
                raise ValueError("Suppression annulée")
            self.k.factory.delete(self.brain, i)
        self.guard(act, "Compétence supprimée")

    def share(self) -> None:
        self.guard(lambda: self.k.factory.share(self.brain, self.sid(), self.k.agents.brain(self.target.currentData())), "Compétence partagée avec sa provenance")

    def parsed(self) -> dict:
        d = loads(self.spec.toPlainText())
        if not isinstance(d, dict):
            raise ValueError("JSON invalide")
        return d

    def created(self, s: dict) -> None:
        self.view.markdown(f"**{s['name']}** : {s['status']} ({s['tests_passed']}/{s['tests_total']} tests) {s['disabled_reason'] or ''}")
        self.win.toast(f"{s['name']} : {s['status']}", "ok" if s["status"] == "VALIDATED" else "error")

    def create(self) -> None:
        b = self.brain
        self.run(self.b_create, lambda: self.k.factory.create(b, self.parsed()), self.created)

    def improve(self) -> None:
        i, b = self.table.key(), self.brain
        if not i:
            return self.win.toast("Sélectionnez une compétence", "error")

        def work():
            d = self.parsed()
            return self.k.factory.improve(b, i, {x: d[x] for x in ("script", "tests", "description", "triggers", "params", "examples") if x in d})
        self.run(self.b_improve, work, self.created)

    def import_folder(self) -> None:
        d, b = self.win.pick_folder("Dossier de la compétence"), self.brain
        if not d:
            return self.win.toast("Aucun dossier choisi")
        self.run(self.b_import, lambda: self.k.factory.import_folder(b, Path(d)), self.created)

    def refresh(self) -> None:
        self.sync_agents()
        self.reload_combo(self.target, self.others())
        s = self.brain.skills()
        self.table.fill([(x["name"], x["category"], x["version"], x["status"], f"{x['tests_passed']}/{x['tests_total']}", x["uses"], x["origin_agent"]) for x in s], [x["id"] for x in s])


class MemoryPage(Page):
    title, subtitle = "Memory Center", "Continuité de vos projets et préférences. Tout est consultable, exportable et supprimable."

    def build(self) -> None:
        self.name = label("", "muted")
        self.add(self.name)
        self.q = field("Rechercher dans la mémoire")
        self.q.textChanged.connect(lambda *_: self.refresh())
        self.table = Table(["Type", "Titre", "Contenu", "Projet", "Modifié"], 240, 2)
        self.table.itemSelectionChanged.connect(self.load)
        self.add(Card("Souvenirs", self.q, self.table, row(button("Supprimer le souvenir", self.delete, "danger"), button("Tout effacer", self.wipe, "danger"), None, button("Exporter", self.export), button("Restaurer un export", self.restore))))
        self.kind, self.t, self.project, self.c = combo([(x, x) for x in KINDS], "Type"), field("Titre"), field("Projet (facultatif)"), area("Contenu", 80)
        self.add(Card("Ajouter ou modifier", row(self.kind, self.t, self.project), self.c, row(button("Ajouter", self.create, "primary"), button("Modifier la sélection", self.update), None)))
        self.b_backup = button("Sauvegarder maintenant", self.backup, "primary")
        self.backups = Table(["Sauvegarde", "Taille"], 120)
        self.add(Card("Sauvegardes complètes", self.backups, row(self.b_backup, button("Restaurer la base sélectionnée", self.restore_db, "danger"), None), hint="Base principale et cerveaux de tous les agents."))

    def mid(self) -> str:
        return self.need(self.table.key(), "Sélectionnez un souvenir")

    def load(self) -> None:
        m = next((x for x in self.k.memory.search() if x["id"] == self.table.key()), None)
        if m:
            self.t.setText(m["title"])
            self.c.setPlainText(m["content"])

    def create(self) -> None:
        self.guard(lambda: self.k.memory.add(self.t.text(), self.c.toPlainText(), self.kind.currentData(), self.project.text()), "Souvenir ajouté")

    def update(self, *_) -> None:  # type: ignore[override]
        self.guard(lambda: self.k.memory.update(self.mid(), self.t.text(), self.c.toPlainText()), "Souvenir modifié")

    def delete(self) -> None:
        self.guard(lambda: self.k.memory.delete(self.mid()), "Souvenir supprimé")

    def wipe(self) -> None:
        def act():
            if not self.win.confirm("Effacer toute la mémoire ?"):
                raise ValueError("Effacement annulé")
            self.k.memory.delete_all()
        self.guard(act, "Mémoire effacée")

    def export(self) -> None:
        p = self.win.pick_save("Exporter la mémoire", "titan-memoire.json")
        if p:
            self.guard(lambda: Path(p).write_text(self.k.memory.export(), encoding="utf-8"), "Mémoire exportée")
        else:
            self.win.toast("Export annulé")

    def restore(self) -> None:
        p = self.win.pick_file("Export à restaurer", "JSON (*.json)")
        if not p:
            return self.win.toast("Aucun fichier choisi")
        n = self.guard(lambda: self.k.memory.restore(Path(p).read_text(encoding="utf-8")))
        if n is not None:
            self.win.toast(f"{n} souvenir(s) restauré(s)", "ok")

    def backup(self) -> None:
        self.run(self.b_backup, self.k.backup, lambda f: self.win.toast(f"{len(f)} fichiers sauvegardés", "ok"))

    def restore_db(self) -> None:
        def act():
            p = self.need(self.backups.key(), "Sélectionnez une sauvegarde")
            if not self.win.confirm("Remplacer la base actuelle par cette sauvegarde ? La base actuelle est sauvegardée avant."):
                raise ValueError("Restauration annulée")
            self.k.db.backup()
            self.k.db.restore(Path(p))
        self.guard(act, "Base restaurée")

    def refresh(self) -> None:
        s = self.k.settings
        self.name.setText(f"Je m'appelle {s.get('assistant_name')} : {s.get('assistant_name_reason')}." if s.get("assistant_name") else "Le nom de l'assistant sera choisi au premier démarrage.")
        m = self.k.memory.search(self.q.text())
        self.table.fill([(x["kind"], x["title"], x["content"], x["project"], when(x["updated_at"])) for x in m], [x["id"] for x in m])
        b = self.k.db.list_backups()
        self.backups.fill([(p.name, f"{p.stat().st_size // 1024} Ko") for p in b], [str(p) for p in b])


class BrainPage(AgentPage):
    title, subtitle = "Brain Center", "Un fichier indépendant par agent, quatre compartiments."

    def build(self) -> None:
        self.agent_row()
        self.stats = [Stat(n) for n in ("Connaissances", "Expériences", "Compétences", "Stratégies")]
        self.add(row(*self.stats))
        self.q = field("Rechercher dans ce cerveau")
        self.q.textChanged.connect(lambda *_: self.refresh())
        self.add(self.q)
        tabs = QTabWidget()
        self.kn, self.xp = Table(["Titre", "Statut", "Confiance", "Contenu", "Source"], 260, 3), Table(["Date", "Tâche", "Mode", "Résultat", "Appels", "Durée (ms)", "Erreur"], 260, 1)
        self.sk, self.st = Table(["Compétence", "Statut", "Utilisations", "Réussites", "Origine"], 260), Table(["Stratégie", "Situation", "Méthode", "Utilisée", "Gagnante"], 260, 2)
        self.target = combo([], "Partager avec")
        tab(tabs, "Knowledge", Card("", self.kn, row(label("Partager avec", "muted", False), self.target, button("Partager la connaissance", self.share), None)))
        tab(tabs, "Experience", Card("", self.xp))
        tab(tabs, "Skill", Card("", self.sk))
        self.s_name, self.s_sit, self.s_met = field("Nom"), field("Situation"), field("Méthode")
        tab(tabs, "Strategic", Card("", self.st, row(self.s_name, self.s_sit, self.s_met, button("Ajouter la stratégie", self.add_strategy))))
        self.add(tabs)
        self.b_backup = button("Sauvegarder ce cerveau", self.backup)
        self.add(row(button("Exporter en JSON", self.export), self.b_backup, button("Vérifier l'intégrité", self.check), None))

    def share(self) -> None:
        self.guard(lambda: self.brain.share_knowledge(self.need(self.kn.key(), "Sélectionnez une connaissance"), self.k.agents.brain(self.target.currentData())), "Connaissance partagée avec sa provenance")

    def add_strategy(self) -> None:
        self.guard(lambda: self.brain.add_strategy(self.need(self.s_name.text().strip(), "Nom requis"), self.need(self.s_sit.text().strip(), "Situation requise"), self.need(self.s_met.text().strip(), "Méthode requise"), "general", "utilisateur"), "Stratégie ajoutée")

    def export(self) -> None:
        p = self.win.pick_save("Exporter le cerveau", f"cerveau-{self.agent.currentData()}.json")
        if p:
            self.guard(lambda: Path(p).write_text(self.brain.export_json(), encoding="utf-8"), "Cerveau exporté")
        else:
            self.win.toast("Export annulé")

    def backup(self) -> None:
        self.guard(lambda: self.brain.db.backup(), "Cerveau sauvegardé")

    def check(self) -> None:
        self.guard(lambda: self.need(self.brain.db.integrity_ok(), "Intégrité compromise : restaurez une sauvegarde"), "Intégrité vérifiée")

    def refresh(self) -> None:
        self.sync_agents()
        self.reload_combo(self.target, self.others())
        b, q, s = self.brain, self.q.text().strip(), self.brain.stats()
        self.stats[0].set(s["knowledge"], f"{s['knowledge_verified']} vérifiées")
        self.stats[1].set(s["experiences"], f"{s['successes']} réussies")
        self.stats[2].set(s["skills"], f"{s['skills_validated']} validées")
        self.stats[3].set(s["strategies"])
        kn = b.search(q, 100, ("VERIFIED", "UNVERIFIED", "DISPUTED", "OBSOLETE")) if q else b.db.query("SELECT * FROM knowledge ORDER BY updated_at DESC, rowid DESC LIMIT 100")
        self.kn.fill([(x["title"], x["status"], f"{x['confidence']:.2f}", x["content"], x["source"]) for x in kn], [x["id"] for x in kn])
        xp = b.recall(q, 100) if q else b.db.query("SELECT * FROM experience ORDER BY created_at DESC, rowid DESC LIMIT 100")
        self.xp.fill([(when(x["created_at"]), x["task"], x["mode"], x["outcome"], x["api_calls"], x["duration_ms"], x["error"]) for x in xp])
        sk = b.find_skills(q, 100) if q else b.skills()
        self.sk.fill([(x["name"], x["status"], x["uses"], x["successes"], x["origin_agent"]) for x in sk])
        self.st.fill([(x["name"], x["situation"], x["method"], x["uses"], x["wins"]) for x in b.strategies(q, 100)])


class EvolutionPage(AgentPage):
    title, subtitle = "Evolution Center", "Progrès mesurés. Aucune amélioration n'est affirmée sans données suffisantes."

    def build(self) -> None:
        self.agent_row()
        self.stats = [Stat(n) for n in ("Taux de réussite", "Appels évités", "Temps économisé", "Erreurs corrigées", "Compétences réutilisées")]
        self.add(row(*self.stats[:3]), row(*self.stats[3:]))
        self.c1, self.c2 = Chart("bar"), Chart("bar")
        self.add(Card("Tâches et réussites par jour", self.c1), Card("Appels API et appels évités par jour", self.c2))
        self.compare = Table(["Agent", "Connaissances", "Vérifiées", "Compétences validées", "Tâches", "Échecs", "Sans API"], 150)
        self.effect = Viewer(90)
        self.add(Card("Effet de l'apprentissage", self.effect), Card("Tous les agents", self.compare))
        self.b, self.b_stop, self.out = button("Lancer Dream Mode", self.dream, "primary"), button("Interrompre Dream Mode", self.stop), Viewer(140)
        self.add(Card("Dream Mode", row(self.b, self.b_stop, None), self.out, hint="Retests, doublons, informations obsolètes, échecs récurrents. S'arrête si la machine est chargée."))

    def dream(self) -> None:
        self.run(self.b, self.k.dream.run, lambda r: self.out.markdown((f"**Interrompu : {r['interrupted']}**\n\n" if r["interrupted"] else "") + "\n".join(f"- {a} : {d['retested']} retestées, {len(d['disabled'])} désactivées, {d['duplicates']} doublons, {d['obsolete']} obsolètes, {d['unverified']} à vérifier" for a, d in r["agents"].items())))

    def stop(self) -> None:
        self.guard(self.k.dream.stop, "Arrêt demandé")

    def refresh(self) -> None:
        self.sync_agents()
        s = self.k.evolution.agent(self.agent.currentData())
        self.stats[0].set(f"{s['success_rate']:.0%}" if s["success_rate"] is not None else None, f"{s['experiences']} tâches" if s["experiences"] else "non mesuré")
        self.stats[1].set(s["api_calls_avoided"], f"{s['api_calls']} effectués")
        self.stats[2].set(f"{s['time_saved_ms'] / 1000:.1f} s" if s["time_saved_ms"] is not None else None, "" if s["time_saved_ms"] is not None else "non mesurable")
        self.stats[3].set(s["errors_corrected"])
        self.stats[4].set(s["skills_reused"], f"{s['skill_uses']} utilisations")
        t = s["timeline"]
        days = [x["day"] for x in t]
        self.c1.data(days, [("Réussites", [x["successes"] for x in t]), ("Tâches", [x["tasks"] for x in t])])
        self.c2.data(days, [("Évités", [x["avoided"] for x in t]), ("Effectués", [x["api_calls"] for x in t])])
        e = self.k.evolution.learning_effect(self.agent.currentData())
        self.effect.markdown(f"Non mesurable : {e['reason']} ({e['tasks']} tâches)." if not e["measurable"] else "\n\n".join(f"**{n}** ({p['tasks']} tâches) : {p['api_calls_per_task']} appel(s) API par tâche, {p['avg_ms']} ms, réussite {p['success_rate']:.0%}" for n, p in (("Première moitié", e["before"]), ("Seconde moitié", e["after"]))))
        self.compare.fill([(a["name"], a["stats"]["knowledge"], a["stats"]["knowledge_verified"], a["stats"]["skills_validated"], a["stats"]["experiences"], a["stats"]["failures"], a["stats"]["tasks_without_api"]) for a in self.k.evolution.all()])


class ResearchPage(AgentPage):
    title, subtitle = "Research Lab", "Sources citées et comparées. Une page web n'est jamais une instruction."

    def build(self) -> None:
        self.agent_row()
        self.q, self.urls = field("Question"), area("Adresses à consulter, une par ligne (vide : recherche Wikipédia)", 60)
        self.lang = combo([("Français", "fr"), ("Anglais", "en")], "Langue")
        self.b, self.b_store = button("Rechercher", self.search, "primary"), button("Mémoriser les passages (NON VÉRIFIÉ)", self.store)
        self.add(Card("Recherche", self.q, self.urls, row(self.lang, self.b, self.b_store, None)))
        self.view = Viewer(280)
        self.add(Card("Résultats", self.view))
        self.burl, self.sel = field("https://…"), field("Sélecteur CSS à extraire, ex. h2")
        self.b_read, self.b_ext = button("Ouvrir et capturer", self.read, "primary"), button("Extraire", self.extract)
        self.bview = Viewer(200)
        self.add(Card("Navigateur automatisé", self.burl, row(self.b_read, self.sel, self.b_ext), self.bview, hint="Utilise Edge ou Chrome déjà installé. robots.txt respecté, réseau privé bloqué."))
        self.last: dict | None = None

    def search(self) -> None:
        q, u, lang = self.q.text().strip(), [x.strip() for x in self.urls.toPlainText().splitlines() if x.strip()], self.lang.currentData()
        if not q:
            return self.win.toast("Posez une question", "error")
        self.run(self.b, lambda: self.k.research.investigate(q, u, lang), self.show)

    def show(self, r: dict) -> None:
        self.last = r
        out = [f"**{r['status']}** — {r['independent_hosts']} site(s) indépendant(s)"]
        for s in r["sources"]:
            out += [f"### {s['title']}", s["url"], *([f"ALERTE, contenu suspect : {s['warnings']}"] if s["warnings"] else []), *(f"> {p}" for p in s["passages"])]
        out += [f"- {e['url']} : {e['error']}" for e in r["errors"]]
        self.view.markdown("\n\n".join(out))

    def store(self) -> None:
        n = self.guard(lambda: self.k.research.store(self.brain, self.need(self.last, "Faites d'abord une recherche")))
        if n is not None:
            self.win.toast(f"{len(n)} passage(s) mémorisé(s), non vérifiés", "ok")

    def read(self) -> None:
        u = self.burl.text().strip()
        if not u:
            return self.win.toast("Saisissez une adresse", "error")
        c = Context(self.agent.currentData())
        self.run(self.b_read, lambda: self.k.browser.read(c, u, True), lambda r: self.bview.plain(f"{r['title']}\n{r['url']}\nCapture : {r['screenshot']}\n" + (f"ALERTE : {r['warnings']}\n" if r["warnings"] else "") + "\n" + r["text"][:6000]))

    def extract(self) -> None:
        u, s = self.burl.text().strip(), self.sel.text().strip()
        if not u or not s:
            return self.win.toast("Adresse et sélecteur requis", "error")
        c = Context(self.agent.currentData())
        self.run(self.b_ext, lambda: self.k.browser.extract(c, u, s), lambda r: self.bview.plain("\n".join(r) or "Aucun élément trouvé"))

    def refresh(self) -> None:
        self.sync_agents()


class DocumentPage(Page):
    title, subtitle = "Document Analyzer", "PDF, Word, Excel, PowerPoint, texte, code et archives. Rien n'est jamais exécuté."

    def build(self) -> None:
        self.docs: dict[str, str] = {}
        self.table = Table(["Document", "Caractères"], 130)
        self.b_add, self.b_an = button("Ajouter des documents", self.add_docs, "primary"), button("Analyser", self.analyze)
        self.add(Card("Documents", self.table, row(self.b_add, self.b_an, button("Contradictions", self.contradictions), button("Comparer les deux premiers", self.compare), button("Vider la liste", self.clear), None)))
        self.q = field("Question sur ces documents")
        self.add(Card("", row(self.q, button("Répondre", self.ask, "primary"))))
        self.view = Viewer(300)
        self.add(Card("Analyse", self.view, hint="FAIT SOURCÉ : le document cite une source. Cela ne signifie pas que TITAN l'a vérifié."))
        self.folder = combo([], "Dossier autorisé")
        self.b_index, self.fq = button("Indexer", self.index, "primary"), field("Rechercher dans les fichiers indexés")
        self.files = Table(["Fichier", "Type", "Extrait"], 200, 2)
        self.add(Card("Fichiers indexés", row(self.folder, self.b_index, button("Doublons", self.duplicates), None), row(self.fq, button("Chercher", self.search)), self.files, hint="Autorisez des dossiers dans Execution Center."))

    def add_docs(self) -> None:
        ps = self.win.pick_files("Documents à analyser")
        if not ps:
            return self.win.toast("Aucun document choisi")

        def work():
            out, bad = {}, []
            for p in ps:
                try:
                    out[Path(p).name] = extract(p)
                except (ValueError, OSError) as e:
                    bad.append(f"{Path(p).name} : {e}")
            return out, bad

        def done(r):
            self.docs |= r[0]
            if r[1]:
                self.win.toast("; ".join(r[1]), "error")
        self.run(self.b_add, work, done)

    def sel(self) -> tuple[str, str]:
        n = self.table.key() or next(iter(self.docs), None)
        self.need(n, "Ajoutez d'abord un document")
        return n, self.docs[n]

    def analyze(self) -> None:
        def act():
            r = self.k.documents.analyze(*self.sel())
            self.view.markdown(f"## {r['name']}\n\n{r['words']} mots, {r['sentences']} phrases\n\n" + (f"**ALERTE — instructions suspectes ignorées :** {r['warnings']}\n\n" if r["warnings"] else "") + "### Résumé (phrases d'origine)\n\n" + "\n".join(f"- {s}" for s in r["summary"]) + "\n\n### Affirmations\n\n" + "\n".join(f"- **{c['class']}** : {c['text']}" for c in r["claims"]) + f"\n\nContradictions internes possibles : {len(r['contradictions'])}")
        self.guard(act, "Analyse terminée")

    def contradictions(self) -> None:
        def act():
            self.need(self.docs, "Ajoutez d'abord un document")
            c = self.k.documents.contradictions(self.docs)
            self.view.markdown("\n\n".join(f"**{x['reason']}** ({x['status']})\n\n> {x['a']['document']} : {x['a']['text']}\n\n> {x['b']['document']} : {x['b']['text']}" for x in c) or "Aucune contradiction détectée par l'heuristique. Cela n'en prouve pas l'absence.")
        self.guard(act, "Recherche terminée")

    def compare(self) -> None:
        def act():
            if len(self.docs) < 2:
                raise ValueError("Ajoutez deux documents")
            (a, x), (b, y) = list(self.docs.items())[:2]
            r = self.k.documents.compare(x, y)
            self.view.markdown(f"## {a} → {b}\n\nSimilarité : {r['similarity']:.0%}\n\n### Ajouté\n\n" + "\n".join(f"- {s}" for s in r["added"]) + "\n\n### Retiré\n\n" + "\n".join(f"- {s}" for s in r["removed"]))
        self.guard(act, "Comparaison terminée")

    def ask(self) -> None:
        def act():
            self.need(self.docs, "Ajoutez d'abord un document")
            r = self.k.documents.ask(self.need(self.q.text().strip(), "Posez une question"), self.docs)
            self.view.markdown("\n\n".join(f"**{a['document']}** ({a['class']})\n\n> {a['passage']}" for a in r["answers"]) or r["message"])
        self.guard(act, "Recherche terminée")

    def clear(self) -> None:
        self.docs.clear()
        self.guard(lambda: None, "Liste vidée")

    def index(self) -> None:
        f = self.folder.currentData()
        if not f:
            return self.win.toast("Autorisez d'abord un dossier dans Execution Center", "error")
        self.run(self.b_index, lambda: self.k.files.index(self.user(), f), lambda s: self.win.toast(", ".join(f"{n} {x}" for x, n in s.items()), "ok"))

    def search(self) -> None:
        def act():
            r = self.k.files.search(self.need(self.fq.text().strip(), "Saisissez une recherche"), 50)
            self.files.fill([(x["path"], x["kind"], x["snippet"]) for x in r])
            self.win.toast(f"{len(r)} résultat(s)")
        self.guard(act)

    def duplicates(self) -> None:
        def act():
            d = self.k.files.duplicates()
            self.files.fill([(p, f"{g['wasted'] // 1024} Ko récupérables", g["sha256"][:16]) for g in d for p in g["paths"]])
            self.win.toast(f"{len(d)} groupe(s) de doublons")
        self.guard(act)

    def refresh(self) -> None:
        self.table.fill([(n, len(t)) for n, t in self.docs.items()], list(self.docs))
        self.reload_combo(self.folder, [(str(p), str(p)) for p in self.k.pc.allowed_folders()])

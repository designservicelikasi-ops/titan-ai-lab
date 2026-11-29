"""Business Intelligence, Execution Center, Cloud, Finance, Activity, QA & Diagnostics, Settings."""

from __future__ import annotations

import json
import threading
from datetime import date
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QLineEdit, QSpinBox, QTabWidget
from titan.business.engine import STUDIES
from titan.reports.engine import PERIODS

from ..widgets import Card, Chart, Page, Stat, Table, Viewer, area, button, combo, field, label, money, row, when
from .knowledge import tab


class BusinessPage(Page):
    title, subtitle = "Business Intelligence", "Calculs sur vos hypothèses, études sur des sources. Aucun chiffre n'est inventé."

    def build(self) -> None:
        tabs = QTabWidget()
        self.nums = {}
        specs = [("price", "Prix de vente", 50), ("variable_cost", "Coût variable", 30), ("fixed_costs", "Coûts fixes mensuels", 1000), ("volume", "Ventes par mois", 80), ("acquisition_cost", "Coût d'acquisition", 0), ("initial_investment", "Investissement initial", 0)]
        for key, name, v in specs:
            s = QDoubleSpinBox()
            s.setRange(0, 1e9)
            s.setDecimals(2)
            s.setValue(v)
            s.setAccessibleName(name)
            self.nums[key] = s
        rows = [row(*(x for k, n, _ in specs[i:i + 3] for x in (label(n, "muted", False), self.nums[k]))) for i in (0, 3)]
        self.econ, self.chart = Viewer(150), Chart("bar")
        tab(tabs, "Rentabilité", Card("Hypothèses (exemple modifiable)", *rows, row(button("Calculer", self.compute, "primary"), None), self.econ), Card("Scénarios : résultat mensuel", self.chart, hint="Prudent : ventes -20 %, coûts variables +10 %. Favorable : ventes +20 %."))
        self.kind, self.topic, self.view = combo([(t, k) for k, (t, _) in STUDIES.items()], "Type d'étude"), field("Sujet"), Viewer(280)
        tab(tabs, "Études", Card("Étude sourcée", row(self.kind, self.topic, button("Générer l'étude", self.study, "primary")), self.view, row(button("Enregistrer l'étude", self.save), None)))
        self.p_name, self.p_idea = field("Nom du projet"), area("Idée", 60)
        tab(tabs, "Plan d'affaires", Card("", self.p_name, self.p_idea, row(button("Générer le plan", self.plan, "primary"), None), hint="Reprend les hypothèses de l'onglet Rentabilité et la dernière étude."))
        self.comp = area("Un concurrent par ligne : nom ; prix ; source ; qualité=4, service=3", 90)
        self.grid = Table(["Concurrent", "Prix", "Moyenne", "Critères notés", "Source"], 150)
        tab(tabs, "Concurrents", Card("", self.comp, row(button("Comparer", self.compete, "primary"), None), self.grid))
        self.add(tabs)
        self.last, self.last_econ = "", None

    def values(self) -> dict:
        return {k: s.value() for k, s in self.nums.items()}

    def compute(self) -> None:
        def act():
            e = self.last_econ = self.k.business.unit_economics(**self.values())
            be = e["break_even_units"]
            self.econ.markdown(f"- Marge unitaire : **{e['unit_margin']:g}** ({e['margin_rate']:.0%})\n- Chiffre d'affaires mensuel : **{e['revenue']:g}**\n- Résultat mensuel : **{e['profit']:g}**\n- Seuil de rentabilité : **{be if be is not None else 'inatteignable (marge négative ou nulle)'}**\n- Retour sur investissement : **{e['payback_months'] if e['payback_months'] is not None else 'non calculable'}** mois\n\n_{e['notice']}_")
            sc = self.k.business.scenarios(self.values())
            self.chart.data(list(sc), [("Résultat mensuel", [x["profit"] for x in sc.values()])])
        self.guard(act, "Calcul effectué")

    def study(self) -> None:
        def act():
            self.last = self.k.business.study(self.kind.currentData(), self.topic.text(), self.k.agents.brain("titan-one"))
            self.view.markdown(self.last)
        self.guard(act, "Étude générée")

    def plan(self) -> None:
        def act():
            self.last = self.k.business.business_plan(self.need(self.p_name.text().strip(), "Nom requis"), self.p_idea.toPlainText(), self.last_econ, self.last if self.last.startswith("# ") and "Plan d'affaires" not in self.last else None)
            self.view.markdown(self.last)
        self.guard(act, "Plan généré : onglet Études")

    def save(self) -> None:
        if not self.last:
            return self.win.toast("Générez d'abord un document", "error")
        p = self.win.pick_save("Enregistrer", "etude.md")
        if p:
            self.guard(lambda: Path(p).write_text(self.last, encoding="utf-8"), "Document enregistré")
        else:
            self.win.toast("Enregistrement annulé")

    def compete(self) -> None:
        def act():
            rows = []
            for line in self.comp.toPlainText().splitlines():
                c = [x.strip() for x in line.split(";")]
                if not c[0]:
                    continue
                crit = dict((k.strip(), float(v)) for k, v in (x.split("=") for x in c[3].split(",") if "=" in x)) if len(c) > 3 else {}
                rows.append({"name": c[0], "price": float(c[1].replace(",", ".")) if len(c) > 1 and c[1] else None, "source": c[2] if len(c) > 2 else "", "criteria": crit})
            g = self.k.business.competitor_grid(rows)
            self.grid.fill([(x["name"], x["price"], x["average"], x["coverage"], x["source"]) for x in g["competitors"]])
        self.guard(act, "Comparaison effectuée")


class ExecutionPage(Page):
    title, subtitle = "Execution Center", "Opérations sur vos dossiers autorisés et développement de projets testés."

    def build(self) -> None:
        tabs = QTabWidget()
        self.folders = Table(["Dossier autorisé"], 110)
        self.path = field("Chemin dans un dossier autorisé (ou relatif à l'espace de travail)")
        self.listing = Table(["Nom", "Type", "Taille"], 200)
        self.content = area("Contenu à écrire", 70)
        tab(tabs, "Fichiers",
            Card("Dossiers autorisés", self.folders, row(button("Autoriser un dossier", self.allow, "primary"), button("Retirer l'accès", self.revoke), None), hint="Les dossiers système, le dossier personnel entier et les fichiers sensibles sont exclus."),
            Card("Opérations", self.path, row(button("Lister", self.ls), button("Lire", self.read), button("Créer le dossier", self.mkdir), button("Ouvrir", self.open), None), self.listing, self.content, row(button("Écrire ce contenu", self.write), button("Exécuter (Python)", self.execute), button("Mettre à la corbeille", self.trash), None)))
        self.plan = Table(["Fichier", "Destination"], 180, 1)
        self.undo_id = ""
        tab(tabs, "Classement", Card("Classement automatique", row(button("Prévisualiser", self.preview, "primary"), button("Appliquer", self.organize), button("Annuler le classement", self.undo), None), self.plan, hint="Utilise le chemin saisi dans l'onglet Fichiers. Toujours réversible."))
        self.trashed = Table(["Élément", "Motif", "Date"], 200)
        tab(tabs, "Corbeille TITAN", Card("", self.trashed, row(button("Restaurer l'élément", self.restore, "primary"), button("Supprimer définitivement", self.purge, "danger"), None)))
        self.app, self.procs = field("Nom de l'application"), Table(["PID", "Processus", "Mémoire (Mo)"], 220, 1)
        tab(tabs, "Système", Card("Applications", row(self.app, button("Ouvrir l'application", self.open_app, "primary"))), Card("Processus", self.procs, row(button("Actualiser les processus", self.ps), None)))
        self.goal, self.b_build = area("Programme à développer", 70), button("Développer (BUILD → TEST → FIX)", self.build_project, "primary")
        self.projects = Table(["Projet", "Objectif", "Statut", "Créé"], 160, 1)
        self.projects.itemSelectionChanged.connect(self.proj_detail)
        self.args, self.out = field("Arguments"), Viewer(200)
        self.b_run, self.b_retest = button("Exécuter le projet", self.run_project), button("Rejouer les tests", self.retest)
        tab(tabs, "Développement", Card("Nouveau projet (TITAN TWO)", self.goal, row(self.b_build, None), hint="Nécessite OpenRouter, sauf si une compétence locale suffit."),
            Card("Projets", self.projects, row(self.args, self.b_run, self.b_retest), row(button("Empaqueter en ZIP", self.package), button("Rapport du projet", self.report), button("Supprimer le projet", self.delete, "danger"), None), self.out))
        self.add(tabs)

    def p(self) -> str:
        return self.need(self.path.text().strip(), "Saisissez un chemin")

    def allow(self) -> None:
        d = self.win.pick_folder("Dossier à autoriser")
        if not d:
            return self.win.toast("Aucun dossier choisi")
        self.guard(lambda: self.k.pc.allow_folder(self.win.authority(), d), "Dossier autorisé")

    def revoke(self) -> None:
        self.guard(lambda: self.k.pc.revoke_folder(self.win.authority(), self.need(self.folders.key(), "Sélectionnez un dossier")), "Accès retiré")

    def ls(self) -> None:
        self.guard(lambda: self.listing.fill([(x["name"], "dossier" if x["dir"] else "fichier", x["size"]) for x in self.k.pc.list_dir(self.user(), self.p())]), "Dossier lu")

    def read(self) -> None:
        self.guard(lambda: self.content.setPlainText(self.k.pc.read_file(self.user(), self.p())), "Fichier lu")

    def mkdir(self) -> None:
        self.guard(lambda: self.k.pc.make_dir(self.user(), self.p()), "Dossier créé")

    def open(self) -> None:
        self.guard(lambda: self.k.pc.open_item(self.user(), self.p()), "Élément ouvert")

    def write(self) -> None:
        self.guard(lambda: self.k.pc.write_file(self.user(), self.p(), self.content.toPlainText()), "Fichier écrit (ancienne version conservée)")

    def execute(self) -> None:
        def act():
            r = self.k.pc.run_python(self.user(), self.p())
            self.content.setPlainText(r.stdout if r.ok else f"{r.stdout}\n{r.error}")
            self.need(r.ok, "Le script a échoué")
        self.guard(act, "Script exécuté dans le bac à sable")

    def trash(self) -> None:
        self.guard(lambda: self.k.pc.trash(self.user(), self.p()), "Mis à la corbeille TITAN")

    def preview(self) -> None:
        self.guard(lambda: self.plan.fill(self.k.pc.plan_organize(self.p())), "Plan calculé, rien n'a été déplacé")

    def organize(self) -> None:
        def act():
            n = len(self.k.pc.plan_organize(self.p()))
            if not self.win.confirm(f"Déplacer {n} fichier(s) ?"):
                raise ValueError("Classement annulé")
            self.undo_id = self.k.pc.organize(self.user(), self.p())
        self.guard(act, "Fichiers classés")

    def undo(self) -> None:
        self.guard(lambda: self.k.pc.undo_organize(self.user(), self.need(self.undo_id, "Aucun classement à annuler")), "Classement annulé")

    def restore(self) -> None:
        self.guard(lambda: self.k.pc.restore(self.user(), self.need(self.trashed.key(), "Sélectionnez un élément")), "Élément restauré")

    def purge(self) -> None:
        def act():
            i = self.need(self.trashed.key(), "Sélectionnez un élément")
            if not self.win.confirm("Suppression irréversible. Continuer ?"):
                raise ValueError("Suppression annulée")
            self.k.pc.delete_permanent(self.user(), i)
        self.guard(act, "Élément supprimé définitivement")

    def open_app(self) -> None:
        self.guard(lambda: self.k.pc.open_app(self.user(), self.need(self.app.text().strip(), "Saisissez un nom")), "Application lancée")

    def ps(self) -> None:
        self.guard(lambda: self.procs.fill([(x["pid"], x["name"], round(x["memory"] / 1e6, 1)) for x in self.k.pc.processes(self.user())]), "Liste à jour")

    def build_project(self) -> None:
        goal = self.goal.toPlainText().strip()
        if not goal:
            return self.win.toast("Décrivez le programme", "error")
        agent, brain, ctx = self.k.agents.get("titan-two"), self.k.agents.brain("titan-two"), self.user()
        self.run(self.b_build, lambda: self.k.dev.build(agent, brain, goal, ctx), lambda r: self.win.toast(f"Projet {r.status} : {r.error or f'{r.tests_run} tests réussis'}", "ok" if r.ok else "error"))

    def pid(self) -> str:
        return self.need(self.projects.key(), "Sélectionnez un projet")

    def proj_detail(self) -> None:
        r = next((x for x in self.k.dev.projects() if x["id"] == self.projects.key()), None)
        if r:
            self.out.plain(r["path"] + "\n" + "\n".join(f"{when(h['ts'], '%H:%M:%S')} {h['phase']} " + ", ".join(f"{a}={b}" for a, b in h.items() if a not in ("ts", "phase")) for h in json.loads(r["history"])))

    def run_project(self) -> None:
        if not self.projects.key():
            return self.win.toast("Sélectionnez un projet", "error")
        i, a, c = self.pid(), self.args.text().split(), self.user()
        self.run(self.b_run, lambda: self.k.dev.run(c, i, a), lambda r: self.out.plain(r.stdout if r.ok else f"{r.stdout}\n{r.error}"))

    def retest(self) -> None:
        if not self.projects.key():
            return self.win.toast("Sélectionnez un projet", "error")
        i = self.pid()
        self.run(self.b_retest, lambda: self.k.dev.retest(i), lambda r: self.out.plain((r.result or {}).get("log") or r.error or ""))

    def package(self) -> None:
        p = self.guard(lambda: self.k.dev.package(self.pid()))
        if p:
            self.win.toast(f"Archive : {p}", "ok")

    def report(self) -> None:
        self.guard(lambda: self.k.reports.project(self.pid()), "Rapport créé : voir Activity Center")

    def delete(self) -> None:
        def act():
            i = self.pid()
            if not self.win.confirm("Supprimer ce projet et ses fichiers ?"):
                raise ValueError("Suppression annulée")
            self.k.dev.delete(i)
        self.guard(act, "Projet supprimé")

    def refresh(self) -> None:
        f = [str(x) for x in self.k.pc.allowed_folders()]
        self.folders.fill([(x,) for x in f], f)
        t = self.k.pc.trash_items()
        self.trashed.fill([(x.get("path"), x.get("why"), when(x.get("at"))) for x in t], [x["id"] for x in t])
        p = self.k.dev.projects()
        self.projects.fill([(x["name"], x["goal"], x["status"], when(x["created_at"])) for x in p], [x["id"] for x in p])


class CloudPage(Page):
    title, subtitle = "Cloud Center", "Facultatif : synchronisation et missions sur votre propre serveur. Le local fonctionne sans lui."

    def build(self) -> None:
        self.state = label("", "muted")
        self.url, self.token = field("https://votre-serveur"), field("Jeton du serveur")
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.b_check, self.b_sync = button("Tester la connexion", self.check), button("Synchroniser", self.sync, "primary")
        self.add(Card("Serveur", self.state, row(self.url, self.token), row(button("Enregistrer le serveur", self.save, "primary"), self.b_check, self.b_sync, button("Déconnecter", self.off), None)))
        self.conf = Table(["Élément", "Version locale", "Version distante"], 130, 1)
        self.add(Card("Conflits", self.conf, row(button("Garder la version locale", lambda: self.resolve("local")), button("Garder la version distante", lambda: self.resolve("remote")), None), hint="Aucune version n'est écrasée sans votre choix."))
        self.goal, self.b_sub, self.b_list = area("Mission à poursuivre sur le serveur, PC éteint", 60), button("Envoyer au cloud", self.submit, "primary"), button("Actualiser les missions", self.load)
        self.missions = Table(["Objectif", "Statut", "Tentatives", "Mise à jour"], 160)
        self.missions.itemSelectionChanged.connect(self.detail)
        self.view = Viewer(140)
        self.add(Card("Missions cloud", self.goal, row(self.b_sub, self.b_list, button("Annuler la mission cloud", self.cancel, "danger"), None), self.missions, self.view))
        self.rows: list[dict] = []

    def save(self) -> None:
        self.guard(lambda: (self.k.cloud.configure(self.url.text(), self.token.text()), self.token.clear()), "Serveur enregistré")

    def off(self) -> None:
        self.guard(self.k.cloud.disconnect, "Serveur déconnecté")

    def check(self) -> None:
        self.run(self.b_check, self.k.cloud.check, ok="Serveur joignable")

    def sync(self) -> None:
        self.run(self.b_sync, self.k.cloud.sync, lambda s: self.win.toast(f"{s['pulled']} reçus, {s['pushed']} envoyés, {s['conflicts']} conflits", "ok"))

    def resolve(self, keep: str) -> None:
        self.guard(lambda: self.k.cloud.resolve(self.need(self.conf.key(), "Sélectionnez un conflit"), keep), "Conflit résolu")

    def submit(self) -> None:
        g = self.goal.toPlainText().strip()
        if not g:
            return self.win.toast("Décrivez la mission", "error")
        self.run(self.b_sub, lambda: self.k.cloud.submit(g), ok="Mission envoyée")

    def load(self) -> None:
        def show(m):
            self.rows = m
            self.missions.fill([(x["objective"], x["status"], x["attempts"], when(x["updated_at"])) for x in m], [x["id"] for x in m])
        self.run(self.b_list, self.k.cloud.missions, show)

    def cancel(self) -> None:
        self.guard(lambda: self.need(self.k.cloud.cancel(self.need(self.missions.key(), "Sélectionnez une mission")), "Mission déjà terminée"), "Mission annulée")

    def detail(self) -> None:
        m = next((x for x in self.rows if x["id"] == self.missions.key()), None)
        if m:
            self.view.markdown(m["result"] or m["error"] or "Pas encore de résultat")

    def refresh(self) -> None:
        c = self.k.cloud
        self.state.setText(f"Connecté à {self.k.settings.get('cloud_url')} — dernière synchronisation : {when(self.k.settings.get_json('last_sync'))}" if c.configured else "Aucun serveur configuré. Voir cloud/docker-compose.yml pour installer le vôtre.")
        x = c.conflicts()
        self.conf.fill([(f"{i['collection']} / {i['item_id']}", json.dumps(i["local"], ensure_ascii=False)[:200], json.dumps(i["remote"], ensure_ascii=False)[:200]) for i in x], [i["id"] for i in x])


class FinancePage(Page):
    title, subtitle = "Finance Center", "Registre que vous tenez. TITAN additionne ; il ne déplace jamais d'argent."

    def build(self) -> None:
        self.stats = [Stat(n) for n in ("Recettes", "Dépenses", "Solde", "Coût API total")]
        self.cur = combo([], "Devise")
        self.cur.currentIndexChanged.connect(lambda *_: self.refresh())
        self.add(row(label("Devise", "muted", False), self.cur, None), row(*self.stats))
        self.chart = Chart("bar")
        self.add(Card("Recettes et dépenses par mois", self.chart))
        self.day, self.kind, self.cat, self.amount, self.ccy, self.note = field("AAAA-MM-JJ", "Date"), combo([("Recette", "income"), ("Dépense", "expense")], "Type"), field("Catégorie"), QDoubleSpinBox(), field("Devise"), field("Note")
        self.day.setText(date.today().isoformat())
        self.ccy.setText("EUR")
        self.ccy.setMaximumWidth(70)
        self.amount.setRange(0, 1e9)
        self.amount.setAccessibleName("Montant")
        self.add(Card("Nouvelle écriture", row(self.day, self.kind, self.cat, self.amount, self.ccy), row(self.note, button("Ajouter l'écriture", self.create, "primary"))))
        self.table = Table(["Date", "Type", "Catégorie", "Montant", "Devise", "Note"], 220, 2)
        self.add(Card("Écritures", self.table, row(button("Supprimer l'écriture", self.delete, "danger"), None)))

    def create(self) -> None:
        self.guard(lambda: self.k.finance.add(self.day.text().strip(), self.kind.currentData(), self.cat.text(), self.amount.value(), self.ccy.text(), self.note.text()), "Écriture ajoutée")

    def delete(self) -> None:
        self.guard(lambda: self.k.finance.delete(self.need(self.table.key(), "Sélectionnez une écriture")), "Écriture supprimée")

    def refresh(self) -> None:
        s = self.k.finance.summary()
        self.reload_combo(self.cur, [(c, c) for c in sorted(s)] or [("EUR", "EUR")])
        v = s.get(self.cur.currentData(), {"income": 0, "expense": 0, "balance": 0})
        for st, key in zip(self.stats, ("income", "expense", "balance"), strict=False):
            st.set(money(v[key]), self.cur.currentData())
        self.stats[3].set(money(self.k.api.stats()['cost'], 4) + ' $', "mesuré par OpenRouter")
        m = self.k.finance.monthly(self.cur.currentData())
        self.chart.data([x["month"] for x in m], [("Recettes", [x["income"] for x in m]), ("Dépenses", [x["expense"] for x in m])])
        f = self.k.finance.list()
        self.table.fill([(x["day"], "recette" if x["kind"] == "income" else "dépense", x["category"], money(x['amount']), x["currency"], x["note"]) for x in f], [x["id"] for x in f])


class ActivityPage(Page):
    title, subtitle = "Activity Center", "Journal complet, appels API justifiés, confirmations et rapports."

    def build(self) -> None:
        tabs = QTabWidget()
        self.level = combo([("Tout", None), ("Information", "INFO"), ("Alertes", "WARNING")], "Niveau")
        self.level.currentIndexChanged.connect(lambda *_: self.refresh())
        self.log = Table(["Date", "Niveau", "Source", "Message"], 320, 3)
        tab(tabs, "Journal", Card("", row(self.level, None), self.log))
        self.calls = Table(["Date", "Agent", "Modèle", "Pourquoi", "Statut", "Jetons", "Coût"], 320, 3)
        tab(tabs, "Appels API", Card("Chaque appel est justifié", self.calls))
        self.appr = Table(["Date", "Agent", "Permission", "Action", "Détail", "Statut"], 260, 4)
        tab(tabs, "Confirmations", Card("", self.appr, row(button("Autoriser une fois", lambda: self.decide(True), "primary"), button("Refuser", lambda: self.decide(False), "danger"), None)))
        self.kind, self.who = combo([(t, k) for k, (t, _) in PERIODS.items()], "Période"), combo(self.agents(), "Agent")
        self.reports, self.view = Table(["Rapport", "Type", "Date"], 160), Viewer(280)
        self.reports.itemSelectionChanged.connect(self.show_report)
        self.fmt = combo([("Markdown", "md"), ("HTML", "html"), ("JSON", "json")], "Format")
        tab(tabs, "Rapports", Card("", row(self.kind, button("Générer le rapport", self.make, "primary"), self.who, button("Rapport de l'agent", self.make_agent), None), self.reports, row(self.fmt, button("Exporter le rapport", self.export), button("Supprimer le rapport", self.delete, "danger"), None), self.view))
        self.add(tabs)

    def decide(self, yes: bool) -> None:
        def act():
            self.k.permissions.decide(self.win.authority(), self.need(self.appr.key(), "Sélectionnez une demande"), yes)
            self.k.missions.retry_waiting()
        self.guard(act, "Action autorisée une fois" if yes else "Action refusée")
        self.win.update_status()

    def make(self) -> None:
        self.guard(lambda: self.k.reports.period(self.kind.currentData()), "Rapport généré")

    def make_agent(self) -> None:
        self.guard(lambda: self.k.reports.agent(self.who.currentData()), "Rapport généré")

    def rid(self) -> str:
        return self.need(self.reports.key(), "Sélectionnez un rapport")

    def show_report(self) -> None:
        if self.reports.key():
            self.view.markdown(self.k.reports.get(self.reports.key())["markdown"])

    def export(self) -> None:
        p = self.guard(lambda: self.k.reports.export(self.rid(), self.fmt.currentData()))
        if p:
            self.win.toast(f"Exporté : {p}", "ok")

    def delete(self) -> None:
        self.guard(lambda: self.k.reports.delete(self.rid()), "Rapport supprimé")

    def refresh(self) -> None:
        db = self.k.db
        self.reload_combo(self.who, self.agents())
        self.log.fill([(when(x["ts"]), x["level"], x["source"], x["message"]) for x in self.k.activity(200, self.level.currentData())])
        self.calls.fill([(when(x["ts"]), x["agent_id"], x["model"], x["reason"], x["status"], x["prompt_tokens"] + x["completion_tokens"], f"{x['cost']:.5f}") for x in db.query("SELECT * FROM api_call ORDER BY id DESC LIMIT 200")])
        a = db.query("SELECT * FROM approval ORDER BY created_at DESC LIMIT 100")
        self.appr.fill([(when(x["created_at"]), x["agent_id"], x["permission"], x["action"], x["detail"], x["status"]) for x in a], [x["id"] for x in a])
        r = self.k.reports.list()
        self.reports.fill([(x["title"], x["kind"], when(x["created_at"])) for x in r], [x["id"] for x in r])


class QAPage(Page):
    title, subtitle = "QA & Diagnostics", "Chaque contrôle exerce réellement le composant. BLOCKED : service non configuré."

    def build(self) -> None:
        self.b = button("Lancer le diagnostic complet", self.diagnose, "primary")
        self.table, self.sumup = Table(["Contrôle", "Statut", "Détail", "ms"], 420, 2), label("Aucun diagnostic lancé.", "muted")
        self.add(Card("Diagnostic", row(self.b, None), self.sumup, self.table))
        self.stats = [Stat(n) for n in ("Processeur", "Mémoire vive", "Disque utilisé", "Réseau", "TITAN")]
        self.add(row(*self.stats[:3]), row(*self.stats[3:]))
        self.c_cpu, self.c_rss = Chart("line", unit=" %"), Chart("line", unit=" Mo")
        self.add(Card("Processeur et mémoire (%)", self.c_cpu), Card("Mémoire occupée par TITAN (Mo)", self.c_rss), row(button("Mesurer maintenant", self.measure), None))

    def diagnose(self) -> None:
        def show(r):
            self.table.fill([(x["name"], x["status"], x["detail"], x["ms"]) for x in r])
            n = {s: sum(x["status"] == s for x in r) for s in ("PASS", "FAIL", "BLOCKED")}
            self.sumup.setText(f"{n['PASS']} réussis, {n['FAIL']} échoués, {n['BLOCKED']} bloqués (services non configurés).")
        self.run(self.b, self.k.diagnostics.run, show, "Diagnostic terminé")

    def measure(self) -> None:
        self.guard(lambda: self.k.monitor.sample(store=True), "Mesure enregistrée")

    def refresh(self) -> None:
        m = self.k.monitor.sample()
        self.stats[0].set(f"{m['cpu_percent']:.0f} %", f"{m['cpus']} cœurs")
        self.stats[1].set(f"{m['ram_percent']:.0f} %", f"{m['ram_total'] / 1e9:.1f} Go au total")
        self.stats[2].set(f"{m['disk_percent']:.0f} %", f"{m['disk_free'] / 1e9:.0f} Go libres")
        self.stats[3].set(f"{m['net_down'] / 1024:.0f} Ko/s", f"envoi {m['net_up'] / 1024:.0f} Ko/s")
        self.stats[4].set(f"{m['titan_rss'] / 1e6:.0f} Mo", f"moteur {self.k.core.name}")
        cpu, ram, rss = (self.k.monitor.history(n, 60) for n in ("cpu_percent", "ram_percent", "titan_rss"))
        n = min(len(cpu), len(ram))
        self.c_cpu.data([when(x["ts"], "%H:%M:%S") for x in cpu[-n:]] if n else [], [("Processeur", [x["value"] for x in cpu[-n:]]), ("Mémoire vive", [x["value"] for x in ram[-n:]])] if n else [])
        self.c_rss.data([when(x["ts"], "%H:%M:%S") for x in rss], [("TITAN", [x["value"] / 1e6 for x in rss])])


class SettingsPage(Page):
    title, subtitle = "Settings", "Les clés sont chiffrées sur cet ordinateur et jamais affichées."

    def build(self) -> None:
        self.key_state, self.key = label("", "muted"), field("Clé OpenRouter (sk-or-…)", "Clé OpenRouter")
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.b_verify = button("Vérifier la connexion", self.verify)
        self.add(Card("OpenRouter", self.key_state, self.key, row(button("Enregistrer la clé", self.save_key, "primary"), self.b_verify, button("Effacer la clé", self.clear_key, "danger"), None), hint="Créez une clé sur openrouter.ai/keys. Les modèles gratuits ont des quotas et peuvent être indisponibles."))
        self.b_cat = button("Actualiser le catalogue", self.load_catalog)
        self.models = Table(["Modèle", "Gratuit", "Contexte", "Prix entrée / M", "Prix sortie / M"], 220)
        self.add(Card("Modèles", row(self.b_cat, button("Utiliser comme modèle de secours", self.fallback), button("Vider les modèles de secours", self.clear_fallback), None), self.models))
        self.checks = {k: QCheckBox(t) for k, t in (("offline_mode", "Mode hors ligne (aucune connexion sortante)"), ("allow_paid_models", "Autoriser les modèles payants"), ("auto_backup", "Sauvegarde quotidienne automatique"), ("animations", "Animations"))}
        self.calls, self.cost, self.retries, self.parallel, self.ram = QSpinBox(), QDoubleSpinBox(), QSpinBox(), QSpinBox(), QSpinBox()
        for w, lo, hi, n in ((self.calls, 0, 10000, "Appels par jour"), (self.cost, 0, 1000, "Coût quotidien"), (self.retries, 0, 6, "Nouvelles tentatives"), (self.parallel, 1, 4, "Missions parallèles"), (self.ram, 50, 99, "Limite de mémoire")):
            w.setRange(lo, hi)
            w.setAccessibleName(n)
        self.add(Card("Limites et comportement", *self.checks.values(), row(label("Appels par jour", "muted", False), self.calls, label("Coût max par jour ($)", "muted", False), self.cost, None), row(label("Nouvelles tentatives", "muted", False), self.retries, label("Missions parallèles", "muted", False), self.parallel, label("Pause si RAM > %", "muted", False), self.ram, None), row(button("Enregistrer les réglages", self.save, "primary"), None)))
        self.locale, self.voice, self.rate = combo([], "Langue de la voix"), combo([], "Voix"), QDoubleSpinBox()
        self.rate.setRange(-1, 1)
        self.rate.setSingleStep(0.1)
        self.rate.setAccessibleName("Vitesse")
        self.b_model, self.v_state = button("Télécharger le modèle de dictée (41 Mo)", self.get_model), label("", "muted")
        self.add(Card("Voix", row(button("Charger les voix", self.load_voices), self.locale, self.voice, label("Vitesse", "muted", False), self.rate, None), row(button("Appliquer et écouter", self.try_voice, "primary"), self.b_model, None), self.v_state, hint="Le microphone reste éteint en dehors d'une dictée."))
        self.api_state = label("", "muted")
        self.b_api = button("Démarrer l'API locale", self.toggle_api)
        self.add(Card("API locale", self.api_state, row(self.b_api, button("Copier le jeton", self.copy_token), None), hint="127.0.0.1 uniquement. Elle ne peut pas confirmer une action sensible."))
        self.where = label("", "muted")
        self.add(Card("Données", self.where, row(button("Ouvrir le dossier de données", self.open_data), None)))

    def save_key(self) -> None:
        self.guard(lambda: (self.k.api.set_key(self.key.text()), self.key.clear()), "Clé enregistrée et chiffrée")
        self.win.update_status()

    def clear_key(self) -> None:
        self.guard(self.k.api.clear_key, "Clé effacée")
        self.win.update_status()

    def verify(self) -> None:
        self.run(self.b_verify, self.k.api.verify, ok="Clé acceptée par OpenRouter")

    def show_models(self, ms: list[dict]) -> None:
        ms = sorted(ms, key=lambda m: (not m["free"], m["id"]))[:300]
        self.models.fill([(m["id"], "oui" if m["free"] else "non", m["context"], f"{m['prompt_price'] * 1e6:.2f}", f"{m['completion_price'] * 1e6:.2f}") for m in ms], [m["id"] for m in ms])

    def load_catalog(self) -> None:
        self.run(self.b_cat, lambda: self.k.api.catalog(refresh=True), lambda ms: (self.show_models(ms), self.win.toast(f"{len(ms)} modèles, dont {sum(m['free'] for m in ms)} gratuits", "ok")))

    def fallback(self) -> None:
        def act():
            m = self.need(self.models.key(), "Sélectionnez un modèle")
            self.k.settings.set_json("fallback_models", list(dict.fromkeys([*(self.k.settings.get_json("fallback_models") or []), m])))
        self.guard(act, "Modèle de secours ajouté")

    def clear_fallback(self) -> None:
        self.guard(lambda: self.k.settings.set_json("fallback_models", []), "Modèles de secours vidés")

    def save(self) -> None:
        def act():
            for k, b in self.checks.items():
                self.k.settings.set(k, b.isChecked())
            for k, w in (("daily_call_limit", self.calls), ("daily_cost_limit", self.cost), ("max_retries", self.retries), ("max_parallel_missions", self.parallel), ("ram_limit_percent", self.ram)):
                self.k.settings.set(k, w.value())
        self.guard(act, "Réglages enregistrés")
        self.win.update_status()

    def load_voices(self) -> None:
        def act():
            self.reload_combo(self.locale, [(n, n) for n, _ in self.win.speaker.locales()])
            self.reload_combo(self.voice, [(n, n) for n, _ in self.win.speaker.voices()])
        self.guard(act, "Voix chargées")

    def try_voice(self) -> None:
        def act():
            self.k.settings.set("voice_rate", self.rate.value())
            if self.locale.currentData():
                self.win.speaker.set_locale(self.locale.currentData())
            if self.voice.currentData():
                self.win.speaker.set_voice(self.voice.currentData())
            self.win.speaker.say("Bonjour, ici TITAN.", self.rate.value())
        self.guard(act, "Voix appliquée")

    def get_model(self) -> None:
        if not self.k.voice.installed():
            return self.win.toast("Le module Vosk n'est pas installé dans cette version", "error")
        self.run(self.b_model, lambda: self.k.voice.download("fr"), ok="Modèle de dictée prêt")

    def toggle_api(self) -> None:
        def act():
            if self.win.api_server:
                return self.win.stop_api_server()
            import uvicorn
            from titan.api import create_app
            s = uvicorn.Server(uvicorn.Config(create_app(self.k), host="127.0.0.1", port=8765, log_config=None))
            s.install_signal_handlers = lambda: None
            threading.Thread(target=s.run, daemon=True, name="titan-api").start()
            self.win.api_server = s
        self.guard(act, "API locale arrêtée" if self.win.api_server else "API locale démarrée")

    def copy_token(self) -> None:
        from PySide6.QtWidgets import QApplication
        from titan.api import api_token
        self.guard(lambda: QApplication.clipboard().setText(api_token(self.k)), "Jeton copié")

    def visit(self) -> None:
        """Form values are loaded on arrival only, so that a background event never erases unsaved edits."""
        s = self.k.settings
        for k, b in self.checks.items():
            b.setChecked(bool(s.get(k)))
        for k, w in (("daily_call_limit", self.calls), ("daily_cost_limit", self.cost), ("max_retries", self.retries), ("max_parallel_missions", self.parallel), ("ram_limit_percent", self.ram), ("voice_rate", self.rate)):
            w.setValue(s.get(k))

    def open_data(self) -> None:
        self.guard(lambda: self.win.open_path(str(self.k.paths.home)), "Dossier ouvert")

    def refresh(self) -> None:
        s = self.k.settings
        why = self.k.api.why_unavailable()
        fb = s.get_json("fallback_models") or []
        self.key_state.setText(("Prêt." if not why else f"Indisponible : {why}.") + (f" Secours : {', '.join(fb)}." if fb else ""))
        cat = s.get_json("openrouter_catalog")
        if cat and not self.models.rowCount():
            self.show_models(cat["models"])
        self.v_state.setText("Dictée : prête." if self.k.voice.ready("fr") else "Dictée : module présent, modèle à télécharger." if self.k.voice.installed() else "Dictée : module Vosk non installé.")
        on = bool(self.win.api_server)
        self.api_state.setText("Active sur http://127.0.0.1:8765" if on else "Arrêtée.")
        self.b_api.setText("Arrêter l'API locale" if on else "Démarrer l'API locale")
        self.where.setText(str(self.k.paths.home))

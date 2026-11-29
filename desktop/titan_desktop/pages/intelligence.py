"""Overview, Command Center, AI Agents, Competition Arena, Mission Center."""

from __future__ import annotations

from collections import Counter

from PySide6.QtWidgets import QCheckBox, QSpinBox, QTabWidget, QVBoxLayout, QWidget
from titan.agents.manager import TOOLS
from titan.security.permissions import Permission
from titan.utils import loads

from ..widgets import Card, Chart, Page, Stat, Table, Viewer, area, button, checks, combo, field, label, row, when

EVENTS = ("mission.finished", "skill.disabled", "security.denied", "dev.finished", "arena.finished", "cloud.synced")


class OverviewPage(Page):
    title, subtitle = "Overview", "État réel de votre espace. Chaque chiffre provient des données enregistrées."

    def build(self) -> None:
        self.hello = label("", "h2")
        self.add(self.hello)
        names = ["Missions actives", "Missions terminées", "Appels API aujourd'hui", "Tâches sans API", "Compétences validées", "Mémoire vive"]
        self.stats = [Stat(n) for n in names]
        self.add(row(*self.stats[:3]), row(*self.stats[3:]))
        self.chart = Chart("bar")
        self.add(Card("Tâches des 14 derniers jours", self.chart, hint="Tous agents confondus"))
        self.approvals = Table(["Agent", "Action", "Détail"], 120, 2)
        self.b_yes, self.b_no = button("Autoriser une fois", lambda: self.decide(True), "primary"), button("Refuser", lambda: self.decide(False), "danger")
        self.add(Card("Confirmations en attente", self.approvals, row(self.b_yes, self.b_no, None)))
        self.activity = Table(["Heure", "Niveau", "Source", "Message"], 200, 3)
        self.add(Card("Activité récente", self.activity))

    def decide(self, yes: bool) -> None:
        def act() -> None:
            i = self.need(self.approvals.key(), "Sélectionnez une demande")
            self.k.permissions.decide(self.win.authority(), i, yes)
            self.k.missions.retry_waiting()
        self.guard(act, "Action autorisée une fois" if yes else "Action refusée")
        self.win.update_status()

    def refresh(self) -> None:
        k = self.k
        name = k.settings.get("assistant_name")
        self.hello.setText(f"Bonjour, je suis {name}." if name else "Bonjour.")
        c = Counter(m["status"] for m in k.missions.list(limit=10000))
        stats = [k.agents.brain(a["id"]).stats() for a in k.agents.list()]
        u, m = k.api.usage_today(), k.monitor.sample()
        self.stats[0].set(sum(c[s] for s in ("PENDING", "RUNNING", "PAUSED", "WAITING_API", "WAITING_APPROVAL")), f"{c['WAITING_API']} en attente d'API")
        self.stats[1].set(c["COMPLETED"], f"{c['FAILED']} en échec")
        self.stats[2].set(u["calls"], f"limite {k.settings.get('daily_call_limit')}")
        self.stats[3].set(sum(s["tasks_without_api"] for s in stats), "réussies localement")
        self.stats[4].set(sum(s["skills_validated"] for s in stats), f"{sum(s['skills_disabled'] for s in stats)} désactivées")
        self.stats[5].set(f"{m['ram_percent']:.0f} %", f"TITAN : {m['titan_rss'] / 1e6:.0f} Mo")
        days: dict[str, list[float]] = {}
        for a in k.agents.list():
            for r in k.agents.brain(a["id"]).timeline(14):
                d = days.setdefault(r["day"], [0, 0])
                d[0] += r["avoided"] or 0
                d[1] += r["tasks"] - (r["avoided"] or 0)
        lab = sorted(days)
        self.chart.data(lab, [("Sans API", [days[d][0] for d in lab]), ("Autres", [days[d][1] for d in lab])])
        p = k.permissions.pending()
        self.approvals.fill([(x["agent_id"], x["action"], x["detail"]) for x in p], [x["id"] for x in p])
        for b in (self.b_yes, self.b_no):
            b.setEnabled(bool(p))
        self.activity.fill([(when(x["ts"], "%H:%M:%S"), x["level"], x["source"], x["message"]) for x in k.activity(12)])


class CommandPage(Page):
    title, subtitle = "Command Center", "Donnez un ordre. Le routeur consulte le cerveau de l'agent avant tout appel externe."

    def build(self) -> None:
        self.agent = combo([("Choix automatique", None), *self.agents()], "Agent")
        self.agent.currentIndexChanged.connect(lambda *_: self.refresh())
        self.input = area("Exemple : Calcule la moyenne de la liste [4, 8, 15]", 80)
        self.b_send = button("Envoyer", self.send, "primary")
        self.b_mission = button("En faire une mission", self.mission)
        self.b_say, self.b_stop = button("Lire la réponse", self.speak), button("Couper la voix", self.hush)
        self.b_mic = button("Dicter", self.dictate, tip="Le micro n'est actif que pendant l'enregistrement")
        self.add(Card("", row(label("Agent", "muted", False), self.agent, None), self.input, row(self.b_send, self.b_mission, None, self.b_mic, self.b_say, self.b_stop)))
        self.answer = Viewer(200)
        self.meta = label("", "muted")
        self.add(Card("Réponse", self.answer, self.meta))
        self.trace = Table(["#", "Étape du routeur", "Constat"], 300, 2)
        self.add(Card("Raisonnement du routeur", self.trace))
        self.history = Table(["Heure", "Agent", "Demande", "Mode", "Statut"], 200, 2)
        self.history.itemSelectionChanged.connect(self.show_old)
        self.add(Card("Historique", self.history))
        self.last = ""

    def send(self) -> None:
        text = self.input.toPlainText().strip()
        if not text:
            return self.win.toast("Écrivez une demande", "error")
        aid = self.agent.currentData()

        def work():
            a = aid or self.k.runtime.best_agent(text)
            self.k.agents.message(a, "user", text)
            r = self.k.runtime.handle(a, text)
            self.k.agents.message(a, "assistant", r.text or r.error or "", {"status": r.status, "mode": r.mode, "request": text})
            return r
        self.run(self.b_send, work, self.show)

    def show(self, r) -> None:
        self.last = r.text
        head = {"DONE": "", "WAITING_API": "**En attente d'OpenRouter.** ", "WAITING_APPROVAL": "**Confirmation requise** (voir Overview). ", "FAILED": "**Échec.** ", "CANCELLED": "**Annulé.** "}[r.status]
        self.answer.markdown(head + (r.text or r.error or ""))
        self.meta.setText(f"{r.agent_id} · {r.mode} · {r.status} · {'vérifié' if r.verified else 'non vérifié'} · {r.api_calls} appel(s) API · {r.duration_ms} ms\n{r.reason}\n" + " · ".join(r.evidence))
        self.trace.fill([(t["step"], t["name"], ", ".join(f"{a} : {b}" for a, b in t["detail"].items()) if isinstance(t["detail"], dict) else t["detail"]) for t in r.trace])

    def mission(self) -> None:
        def act():
            mid = self.k.missions.create(self.input.toPlainText(), agent_id=self.agent.currentData())
            self.k.missions.start(mid)
        self.guard(act, "Mission lancée : voir Mission Center")

    def speak(self) -> None:
        self.guard(lambda: self.win.speaker.say(self.need(self.last, "Aucune réponse à lire"), float(self.k.settings.get("voice_rate"))))

    def hush(self) -> None:
        self.guard(self.win.speaker.stop, "Voix coupée")

    def dictate(self) -> None:
        rec = self.win.recorder
        if not rec.active:
            def begin():
                if not self.k.voice.ready("fr"):
                    raise ValueError("Dictée indisponible : installez Vosk et téléchargez le modèle français (Paramètres)")
                rec.start()
                self.b_mic.setText("Arrêter et transcrire")
            return self.guard(begin)
        self.b_mic.setText("Dicter")
        wav = rec.stop()

        def work():
            try:
                return self.k.voice.transcribe(wav, "fr")
            finally:
                wav.unlink(missing_ok=True)
        self.run(self.b_mic, work, lambda t: self.input.setPlainText(self.need(t, "Rien n'a été compris")))

    def show_old(self) -> None:
        m = self.history.key()
        if m:
            self.answer.markdown(m)
            self.last = m

    def refresh(self) -> None:
        self.reload_combo(self.agent, [("Choix automatique", None), *self.agents()])
        ids = [self.agent.currentData()] if self.agent.currentData() else [a for _, a in self.agents()]
        rows = sorted((m for a in ids for m in self.k.agents.history(a, 60) if m["role"] == "assistant"), key=lambda m: -m["id"])[:60]
        meta = [loads(m["meta"], {}) for m in rows]
        self.history.fill([(when(m["created_at"], "%H:%M:%S"), m["agent_id"], x.get("request", ""), x.get("mode", ""), x.get("status", "")) for m, x in zip(rows, meta, strict=True)], [m["content"] for m in rows])


class AgentsPage(Page):
    title, subtitle = "AI Agents", "Trois agents fondateurs, jusqu'à quinze au total. Les permissions ne peuvent être changées que par vous."

    def build(self) -> None:
        self.table = Table(["Agent", "Rôle", "Domaines", "Actif", "Tâches", "Réussite", "Compétences"], 200)
        self.table.itemSelectionChanged.connect(self.load)
        self.add(Card("Équipe", self.table))
        self.f_model, self.f_role, self.f_dom = field("Modèle OpenRouter préféré (vide = automatique)"), field("Rôle"), field("Domaines, séparés par des virgules")
        self.f_pers, self.f_obj, self.f_inst = area("Personnalité", 56), area("Objectifs, un par ligne", 56), area("Instructions", 80)
        self.f_on = QCheckBox("Agent actif")
        gt, self.tools = checks([(t, t) for t in TOOLS], 3)
        gp, self.perms = checks([(p.value, p) for p in Permission], 3)
        self.add(Card("Profil", row(self.f_role, self.f_dom), self.f_model, self.f_pers, self.f_obj, self.f_inst, label("Outils", "muted"), gt, self.f_on, row(button("Enregistrer le profil", self.save, "primary"), button("Supprimer l'agent", self.delete, "danger"), None)))
        self.add(Card("Permissions", gp, row(button("Appliquer les permissions", self.grant, "primary"), None), hint="FINANCIAL_ACTION, publications, messages et suppressions définitives demandent toujours une confirmation, même accordées."))
        self.n_name, self.n_role, self.n_dom = field("Nom"), field("Rôle"), field("Domaines")
        self.add(Card("Agent Factory", row(self.n_name, self.n_role, self.n_dom), row(button("Créer l'agent", self.create, "primary"), None), hint="Un nouvel agent commence avec READ et ANALYZE uniquement."))

    def aid(self) -> str:
        return self.need(self.table.key(), "Sélectionnez un agent")

    def load(self) -> None:
        i = self.table.key()
        if not i:
            return
        a = self.k.agents.get(i)
        self.f_role.setText(a["role"])
        self.f_dom.setText(", ".join(a["domains"]))
        self.f_model.setText(a["model"])
        self.f_pers.setPlainText(a["personality"])
        self.f_obj.setPlainText("\n".join(a["objectives"]))
        self.f_inst.setPlainText(a["instructions"])
        self.f_on.setChecked(bool(a["enabled"]))
        for t, b in self.tools.items():
            b.setChecked(t in a["tools"])
        for p, b in self.perms.items():
            b.setChecked(p in a["permissions"])

    def save(self) -> None:
        self.guard(lambda: self.k.agents.update(self.aid(), role=self.f_role.text(), domains=[d.strip() for d in self.f_dom.text().split(",") if d.strip()], model=self.f_model.text().strip(), personality=self.f_pers.toPlainText(),
                                                objectives=[o for o in self.f_obj.toPlainText().splitlines() if o.strip()], instructions=self.f_inst.toPlainText(), tools=[t for t, b in self.tools.items() if b.isChecked()], enabled=self.f_on.isChecked()), "Profil enregistré")

    def grant(self) -> None:
        def act():
            i, new = self.aid(), {p for p, b in self.perms.items() if b.isChecked()}
            extra = new - self.k.permissions.granted(i)
            if extra and not self.win.confirm(f"Accorder à {i} : {', '.join(sorted(extra))} ?"):
                raise ValueError("Permissions inchangées")
            self.k.permissions.set_grants(self.win.authority(), i, new)
        self.guard(act, "Permissions appliquées")

    def create(self) -> None:
        def act():
            self.k.agents.create(self.n_name.text(), self.n_role.text(), domains=[d.strip() for d in self.n_dom.text().split(",") if d.strip()] or None)
            for f in (self.n_name, self.n_role, self.n_dom):
                f.clear()
        self.guard(act, "Agent créé avec son propre cerveau")

    def delete(self) -> None:
        def act():
            i = self.aid()
            if self.k.agents.get(i)["builtin"]:
                raise ValueError("Les agents fondateurs ne peuvent pas être supprimés")
            if not self.win.confirm(f"Supprimer {i} ? Son cerveau est conservé sur le disque."):
                raise ValueError("Suppression annulée")
            self.k.agents.delete(i)
        self.guard(act, "Agent supprimé, cerveau conservé")

    def refresh(self) -> None:
        rows, keys = [], []
        for a in self.k.evolution.all():
            s = a["stats"]
            rows.append((a["name"], a["role"], ", ".join(a["domains"]), "oui" if a["enabled"] else "non", s["experiences"], f"{s['success_rate']:.0%}" if s["success_rate"] is not None else "non mesuré", f"{s['skills_validated']}/{s['skills']}"))
            keys.append(a["id"])
        self.table.fill(rows, keys)
        if self.table.key() is None:
            self.table.selectRow(0)


class ArenaPage(Page):
    title, subtitle = "Competition Arena", "Les agents résolvent séparément ; la preuve exécutée l'emporte sur l'éloquence."

    def build(self) -> None:
        self.goal = area("Objectif complexe à soumettre aux agents", 80)
        self.grid, self.boxes = checks(self.agents(), 4, [a for _, a in self.agents()][:3])
        self.force = QCheckBox("Forcer même si la tâche est simple")
        self.b = button("Lancer la confrontation", self.go, "primary")
        self.add(Card("", self.goal, self.grid, self.force, row(self.b, None)))
        self.scores = Table(["Agent", "Statut", "Total", "Exactitude", "Qualité", "Faisabilité", "Sécurité", "Robustesse", "Temps", "Coût"], 150)
        self.scores.itemSelectionChanged.connect(self.detail)
        self.view = Viewer(180)
        self.add(Card("Comparaison", self.scores, self.view, hint="« — » : critère non évalué. Il est exclu du total, jamais deviné."))
        self.hist = Table(["Date", "Objectif", "Statut", "Gagnant"], 160, 1)
        self.hist.itemSelectionChanged.connect(self.open_old)
        self.add(Card("Historique", self.hist))
        self.entries: list[dict] = []

    def go(self) -> None:
        goal, ids, force = self.goal.toPlainText().strip(), [i for i, b in self.boxes.items() if b.isChecked()], self.force.isChecked()
        if not goal:
            return self.win.toast("Écrivez un objectif", "error")
        self.run(self.b, lambda: self.k.arena.compete(goal, ids, force), self.show)

    def show(self, r: dict) -> None:
        self.entries = r.get("entries", [])
        self.scores.fill([(e["agent_id"], e["status"], e["total"], *(e["scores"][c] for c in ("exactitude", "qualité", "faisabilité", "sécurité", "robustesse", "temps", "coût"))) for e in self.entries])
        self.view.markdown(f"**Gagnant : {r.get('winner') or 'aucun'}** — statut {r.get('status')}. " + (f"Compétence partagée avec {', '.join(r['shared'])}." if r.get("shared") else ""))

    def detail(self) -> None:
        n = self.scores.key()
        if n is not None and n < len(self.entries):
            e = self.entries[n]
            self.view.markdown((e["text"] or e["error"] or "") + "\n\n" + "\n".join(f"- {x}" for x in e["evidence"]))

    def open_old(self) -> None:
        a = next((x for x in self.k.arena.history() if x["id"] == self.hist.key()), None)
        if a:
            self.show(a["result"] | {"winner": a["winner"], "status": a["status"]})

    def refresh(self) -> None:
        if set(self.boxes) != {i for _, i in self.agents()}:
            while self.grid.count():
                self.grid.takeAt(0).widget().deleteLater()
            for n, (name, i) in enumerate(self.agents()):
                b = QCheckBox(name)
                b.setChecked(n < 3)
                self.grid.addWidget(b, n // 4, n % 4)
                self.boxes[i] = b
            self.boxes = {i: self.boxes[i] for _, i in self.agents()}
        h = self.k.arena.history()
        self.hist.fill([(when(a["created_at"]), a["objective"], a["status"], a["winner"]) for a in h], [a["id"] for a in h])


class MissionPage(Page):
    title, subtitle = "Mission Center", "Missions persistantes : elles reprennent après une coupure, une panne d'API ou un redémarrage."

    def build(self) -> None:
        tabs = QTabWidget()
        self.add(tabs)
        m, v = QWidget(), QVBoxLayout()
        m.setLayout(v)
        self.goal = area("Objectif. Séparez les étapes par « puis », un point-virgule ou une liste numérotée.", 80)
        self.agent = combo([("Attribution automatique", None), *self.agents()], "Agent")
        self.prio, self.budget = QSpinBox(), QSpinBox()
        self.prio.setRange(1, 5)
        self.prio.setValue(3)
        self.budget.setRange(0, 500)
        self.budget.setValue(20)
        self.prio.setAccessibleName("Priorité")
        self.budget.setAccessibleName("Budget d'appels API")
        gp, self.perms = checks([(p.value, p) for p in Permission], 3, [Permission.READ, Permission.ANALYZE, Permission.CREATE, Permission.EXECUTE])
        v.addWidget(Card("Nouvelle mission", self.goal, row(self.agent, label("Priorité (1 = haute)", "muted", False), self.prio, label("Budget API", "muted", False), self.budget, None), gp, row(button("Créer et démarrer", self.create, "primary"), None)))
        self.table = Table(["Créée", "Objectif", "Statut", "Phase", "Appels"], 220, 1)
        self.table.itemSelectionChanged.connect(self.detail)
        v.addWidget(Card("Missions", self.table, row(button("Démarrer / reprendre", self.resume, "primary"), button("Pause", lambda: self.act("pause")), button("Annuler", lambda: self.act("cancel"), "danger"), button("Créer un rapport", self.report), None)))
        self.subs = Table(["#", "Étape", "Agent", "Statut", "Mode", "Erreur"], 130, 1)
        self.view, self.logs = Viewer(220), Table(["Heure", "Phase", "Message"], 180, 2)
        v.addWidget(Card("Étapes", self.subs))
        v.addWidget(Card("Résultat", self.view))
        v.addWidget(Card("Journal", self.logs))
        tabs.addTab(m, "Missions")
        tabs.addTab(self.automations(), "Automatisations")

    def automations(self) -> QWidget:
        w, v = QWidget(), QVBoxLayout()
        w.setLayout(v)
        self.a_name = field("Nom de l'automatisation")
        self.a_trig = combo([("Toutes les N minutes", "interval"), ("Chaque jour à HH:MM", "daily"), ("Sur événement", "event"), ("Si une mesure dépasse", "condition")], "Déclencheur")
        self.a_val = field("60", "Valeur du déclencheur")
        self.a_trig.currentIndexChanged.connect(lambda *_: self.a_val.setPlaceholderText({"interval": "60", "daily": "08:30", "event": "mission.finished", "condition": "ram_percent > 85"}[self.a_trig.currentData()]))
        self.a_act = combo([("Lancer une mission", "mission"), ("Sauvegarder", "backup"), ("Produire un rapport", "report"), ("Dream Mode", "dream"), ("Synchroniser le cloud", "sync"), ("Afficher une notification", "notify")], "Action")
        self.a_arg = field("Objectif, type de rapport (daily…) ou message")
        v.addWidget(Card("Nouvelle automatisation", row(self.a_name), row(self.a_trig, self.a_val), row(self.a_act, self.a_arg), row(button("Créer l'automatisation", self.a_create, "primary"), None)))
        self.a_table = Table(["Nom", "Déclencheur", "Action", "Active", "Dernière", "Prochaine"], 160)
        v.addWidget(Card("Automatisations", self.a_table, row(button("Activer / désactiver", self.a_toggle), button("Exécuter maintenant", self.a_run), button("Supprimer l'automatisation", self.a_delete, "danger"), None)))
        self.a_logs = Table(["Heure", "Automatisation", "Statut", "Détail"], 160, 3)
        v.addWidget(Card("Journal des automatisations", self.a_logs))
        return w

    def mid(self) -> str:
        return self.need(self.table.key(), "Sélectionnez une mission")

    def create(self) -> None:
        def act():
            if self.k.stopped:
                raise ValueError("Arrêt d'urgence actif : cliquez d'abord sur Reprendre")
            i = self.k.missions.create(self.goal.toPlainText(), agent_id=self.agent.currentData(), priority=self.prio.value(), budget_calls=self.budget.value(), permissions=[p for p, b in self.perms.items() if b.isChecked()])
            self.k.missions.start(i)
            self.goal.clear()
        self.guard(act, "Mission démarrée")

    def resume(self) -> None:
        def act():
            if self.k.stopped:
                raise ValueError("Arrêt d'urgence actif : cliquez d'abord sur Reprendre")
            i = self.mid()
            s = self.k.missions.get(i)["status"]
            if s in ("COMPLETED", "CANCELLED", "RUNNING"):
                raise ValueError(f"Mission {s} : rien à reprendre")
            self.k.missions.start(i) if s == "PENDING" else self.k.missions.resume(i)
        self.guard(act, "Mission reprise")

    def act(self, what: str) -> None:
        def go():
            i = self.mid()
            s = self.k.missions.get(i)["status"]
            if s in ("COMPLETED", "CANCELLED", "FAILED"):
                raise ValueError(f"Mission déjà terminée ({s})")
            getattr(self.k.missions, what)(i)
        self.guard(go, "Mission mise en pause" if what == "pause" else "Mission annulée")

    def report(self) -> None:
        self.guard(lambda: self.k.reports.mission(self.mid()), "Rapport créé : voir Activity Center")

    def detail(self) -> None:
        i = self.table.key()
        if not i:
            return
        m = self.k.missions.get(i)
        self.subs.fill([(s["position"] + 1, s["title"], s["agent_id"], s["status"], s["mode"], s["error"]) for s in m["subtasks"]])
        self.view.markdown((m["result"] or {}).get("report") or f"**{m['status']}** {m['error'] or 'Résultat non disponible pour le moment.'}")
        self.logs.fill([(when(x["ts"], "%H:%M:%S"), x["phase"], x["message"]) for x in self.k.missions.logs(i)])

    # automations
    def a_create(self) -> None:
        def act():
            t, v = self.a_trig.currentData(), self.a_val.text().strip() or self.a_val.placeholderText()
            if t == "interval":
                cfg = {"minutes": int(v)}
            elif t == "condition":
                p = v.split()
                if len(p) != 3:
                    raise ValueError("Format attendu : ram_percent > 85")
                cfg = {"metric": p[0], "op": p[1], "value": float(p[2])}
            else:
                cfg = {"time" if t == "daily" else "topic": v}
            a, arg = self.a_act.currentData(), self.a_arg.text().strip()
            if a in ("mission", "notify") and not arg:
                raise ValueError("Précisez l'objectif ou le message")
            self.k.automation.create(self.a_name.text(), t, cfg, a, {"mission": {"objective": arg}, "notify": {"message": arg}, "report": {"kind": arg or "daily"}}.get(a, {}))
            self.a_name.clear()
        self.guard(act, "Automatisation créée")

    def a_row(self) -> dict:
        i = self.need(self.a_table.key(), "Sélectionnez une automatisation")
        return next(a for a in self.k.automation.list() if a["id"] == i)

    def a_toggle(self) -> None:
        self.guard(lambda: (lambda a: self.k.automation.set_enabled(a["id"], not a["enabled"]))(self.a_row()), "État modifié")

    def a_run(self) -> None:
        self.guard(lambda: self.need(self.k.automation.fire(self.a_row()), "L'action a échoué : voir le journal"), "Automatisation exécutée")

    def a_delete(self) -> None:
        self.guard(lambda: self.k.automation.delete(self.a_row()["id"]), "Automatisation supprimée")

    def refresh(self) -> None:
        self.reload_combo(self.agent, [("Attribution automatique", None), *self.agents()])
        ms = self.k.missions.list()
        self.table.fill([(when(m["created_at"]), m["objective"], m["status"], m["phase"], m["calls_used"]) for m in ms], [m["id"] for m in ms])
        self.detail()
        au = self.k.automation.list()
        self.a_table.fill([(a["name"], f"{a['trigger_type']} {a['trigger_config']}", a["action_type"], "oui" if a["enabled"] else "non", when(a["last_run"]), when(a["next_run"])) for a in au], [a["id"] for a in au])
        self.a_logs.fill([(when(x["ts"]), x["name"] or x["automation_id"], x["status"], x["detail"]) for x in self.k.automation.logs(limit=40)])

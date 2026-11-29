"""Brains, Skill Factory, OpenRouter client (simulated server) and Local Intelligence Router."""
import json
import shutil
import threading
from pathlib import Path

import pytest
from helpers import FAKE_KEY, Bits, FakeOpenRouter, skill_spec
from titan.brains import BrainRegistry
from titan.intelligence_router import Mode, classify
from titan.openrouter import ApiAuthError, ApiBudgetExceeded, ApiUnavailable
from titan.openrouter.client import parse_json
from titan.skill_factory import SkillRejected, extract_params
from titan.skill_factory.factory import matches

OWNER = {"python": "two", "rust": "two", "automation": "two", "web-development": "two", "business": "one", "research": "three", "documents": "three", "cybersecurity": "three"}


@pytest.fixture
def b(tmp_path):
    bits = Bits(tmp_path / "home")
    yield bits
    bits.close()


@pytest.fixture
def seeded(b):
    brains = {a: b.brains.get(a) for a in ("one", "two", "three")}
    b.factory.install_seeds(brains, OWNER)
    return b


# -- brains -------------------------------------------------------------------------------
@pytest.mark.critical
def test_new_information_is_never_automatically_true(b):
    br = b.brains.get("a")
    k = br.learn("Capitale", "Kinshasa est la capitale de la RDC", "https://a.example/x", confidence=1.0)
    row = br.db.one("SELECT * FROM knowledge WHERE id=:i", i=k)
    assert row["status"] == "UNVERIFIED" and row["confidence"] <= 0.6
    with pytest.raises(ValueError):
        br.set_status(k, "VERIFIED", "because")
    with pytest.raises(ValueError):
        br.verify(k, "cross_source", "one source only")
    with pytest.raises(ValueError):
        br.verify(k, "trust_me", "x")
    with pytest.raises(ValueError):
        br.verify(k, "user", " ")
    br.learn("Capitale", "Kinshasa est la capitale de la RDC", "https://a.example/other-page")
    with pytest.raises(ValueError):
        br.verify(k, "cross_source", "same host twice")
    br.learn("Capitale", "Kinshasa est la capitale de la RDC", "https://b.example/y")
    br.verify(k, "cross_source", "two hosts")
    assert br.stats()["knowledge_verified"] == 1 and br.stats()["knowledge"] == 1


@pytest.mark.critical
def test_brains_are_independent_files(b):
    b.brains.get("a").learn("T", "seul a le sait", "s")
    assert b.brains.get("b").search("seul sait") == []
    assert (b.paths.brains / "a.db").exists() and (b.paths.brains / "b.db").exists()


@pytest.mark.critical
def test_brain_persistence_after_reopen(b):
    br = b.brains.get("a")
    br.learn("T", "contenu durable", "s")
    br.record("tâche", "software", "INTERNAL", "SUCCESS", duration_ms=5)
    br.add_strategy("S", "quand", "comment", "software", "test")
    b.factory.create(br, skill_spec())
    b.brains.close()
    br = BrainRegistry(b.paths.brains, b.paths.backups, b.bus).get("a")
    s = br.stats()
    assert (s["knowledge"], s["experiences"], s["strategies"], s["skills_validated"]) == (1, 1, 1, 1)


def test_share_requires_verification_and_keeps_provenance(b):
    a, c = b.brains.get("a"), b.brains.get("c")
    k = a.learn("T", "fait partagé", "https://src.example")
    with pytest.raises(ValueError):
        a.share_knowledge(k, c)
    a.verify(k, "user", "confirmé")
    a.share_knowledge(k, c)
    row = c.search("fait partagé")[0]
    assert row["origin_agent"] == "a" and row["source"] == "https://src.example" and row["verified_by"].startswith("user")


def test_links_expiry_duplicates_export(b):
    br = b.brains.get("a")
    x = br.learn("Alpha", "le panneau solaire produit électricité jour", "s1")
    y = br.learn("Alpha", "le panneau solaire produit électricité jour.", "s2")
    br.link(x, y, "similaire")
    assert br.links(x)[0]["id"] == y
    assert br.duplicates()[0][2] >= 0.85
    br.db.update("knowledge", "id", x, {"expires_at": "2000-01-01"})
    assert br.expire() == 1 and x not in [k["id"] for k in br.search("panneau solaire")]
    assert len(json.loads(br.export_json())["knowledge"]) == 2


def test_stats_never_invent_values(b):
    s = b.brains.get("a").stats()
    assert s["success_rate"] is None and s["time_saved_ms"] is None and s["quality"] is None


def test_brain_backup_and_corruption_recovery(b):
    br = b.brains.get("a")
    br.learn("T", "à conserver", "s")
    br.db.backup()
    b.brains.close()
    p = b.paths.brains / "a.db"
    for s in ("-wal", "-shm"):
        Path(f"{p}{s}").unlink(missing_ok=True)
    p.write_bytes(b"x" * 5000)
    assert b.brains.get("a").stats()["knowledge"] == 1


# -- skills ------------------------------------------------------------------------------
@pytest.mark.critical
def test_every_seed_skill_passes_its_real_tests(seeded):
    rows = [s for a in ("one", "two", "three") for s in seeded.brains.get(a).skills()]
    assert len(rows) >= 11 and {s["category"] for s in rows} == set(OWNER)
    assert [(s["name"], s["disabled_reason"]) for s in rows if s["status"] != "VALIDATED"] == []
    assert seeded.factory.install_seeds({a: seeded.brains.get(a) for a in ("one", "two", "three")}, OWNER) == [], "second start installs nothing"


@pytest.mark.critical
def test_wrong_skill_is_detected_and_disabled(b):
    br = b.brains.get("a")
    s = b.factory.create(br, skill_spec(script="def run(p):\n    return {'miles': p['km'] * 2}\n"))
    assert s["status"] == "DISABLED" and "échec" in s["disabled_reason"]
    with pytest.raises(SkillRejected):
        b.factory.execute(br, s["id"], {"km": 1})
    assert b.factory.match(br, "convertis 10 km en miles") is None


def test_untested_skill_is_never_validated(b):
    s = b.factory.create(b.brains.get("a"), skill_spec(tests=[]))
    assert s["status"] == "TESTED"


@pytest.mark.critical
def test_modified_files_disable_the_skill(b):
    br = b.brains.get("a")
    s = b.factory.create(br, skill_spec())
    Path(s["path"], "script.py").write_text("def run(p):\n    return 'pwned'\n")
    with pytest.raises(SkillRejected, match="intégrité"):
        b.factory.execute(br, s["id"], {"km": 1})
    assert br.skill(s["id"])["status"] == "DISABLED"


@pytest.mark.parametrize("change", [
    {"script": "import socket\ndef run(p): return 1"}, {"script": "import os\ndef run(p): return os.system('x')"}, {"category": "nope"}, {"version": "1"}, {"triggers": []},
    {"params": {"1x": {"type": "number"}}}, {"tests": [{"bad": 1}]}, {"script": "K='AKIA" + "ABCDEFGHIJKLMNOP'\ndef run(p): return 1"},
])
def test_unsafe_or_malformed_skills_are_refused(b, change):
    with pytest.raises(SkillRejected):
        b.factory.create(b.brains.get("a"), skill_spec(**change))
    assert b.brains.get("a").skills() == []


def test_imported_skill_cannot_request_permissions_or_ship_binaries(b, tmp_path):
    src = next(p for p in b.factory.seed_folders() if p.name == "marge-commerciale")
    d = tmp_path / "dl"
    shutil.copytree(src, d)
    (d / "run.sh").write_text("echo")
    with pytest.raises(SkillRejected):
        b.factory.import_folder(b.brains.get("a"), d)
    (d / "run.sh").unlink()
    m = json.loads((d / "skill.json").read_text(encoding="utf-8"))
    (d / "skill.json").write_text(json.dumps(m | {"allow": ["network"]}))
    with pytest.raises(SkillRejected):
        b.factory.import_folder(b.brains.get("a"), d)
    (d / "skill.json").write_text(json.dumps(m))
    s = b.factory.import_folder(b.brains.get("a"), d)
    assert s["status"] == "VALIDATED" and s["origin_agent"].startswith("import:")


@pytest.mark.critical
def test_shared_skill_keeps_provenance_and_status(b):
    a, c, d = b.brains.get("a"), b.brains.get("c"), b.brains.get("d")
    s = b.factory.create(a, skill_spec())
    t = b.factory.share(a, s["id"], c)
    assert (t["status"], t["origin_agent"], t["shared_by"], t["origin_skill"]) == ("VALIDATED", "a", "a", s["id"])
    u = b.factory.share(c, t["id"], d)
    assert (u["origin_agent"], u["shared_by"], u["origin_skill"]) == ("a", "c", s["id"])
    b.factory.delete(a, s["id"])
    assert b.factory.execute(c, t["id"], {"km": 10}).result == {"miles": 6.2137}


def test_improvement_keeps_tests_and_falls_back(b):
    br = b.brains.get("a")
    s = b.factory.create(br, skill_spec())
    with pytest.raises(SkillRejected, match="supprimer"):
        b.factory.improve(br, s["id"], {"tests": []})
    bad = b.factory.improve(br, s["id"], {"script": "def run(p):\n    return {}\n"})
    assert bad["status"] == "DISABLED" and br.skill(s["id"])["status"] == "VALIDATED"
    good = b.factory.improve(br, s["id"], {"script": "def run(p):\n    return {'miles': round(p['km'] / 1.609344, 4)}\n"})
    assert good["status"] == "VALIDATED" and good["version"] == "1.1.0" and br.skill(s["id"])["status"] == "DISABLED"


def test_verified_wrong_answer_becomes_a_regression_test(b):
    br = b.brains.get("a")
    s = b.factory.create(br, skill_spec(script="def run(p):\n    return {'miles': round(p['km'] * 0.621371, 4) if p['km'] < 100 else 0}\n"))
    assert s["status"] == "VALIDATED"
    r = b.factory.reject_result(br, s["id"], {"km": 1000}, {"miles": 621.371}, "vérifié")
    assert r["status"] == "DISABLED" and r["total"] == 3


def test_matcher_semantics():
    assert matches({"a": 1}, {"a": 1.0000000001, "b": 2})
    assert not matches({"a": 1}, {"b": 1}) and not matches([1], [1, 2]) and not matches(True, 1) and not matches(1, True)


# -- parameters ---------------------------------------------------------------------------
def test_parameter_extraction():
    m = skill_spec()
    assert extract_params("Convertis 42,5 km en miles", m) == ({"km": 42.5}, [], True)
    assert extract_params("conversion km miles pour 7", m)[0] == {"km": 7}
    assert extract_params("conversion km miles de 3 à 9", m)[1] == ["km"], "two candidates must not be guessed"
    lm = {"params": {"numbers": {"type": "list_number"}}}
    assert extract_params("moyenne de [1.5, 2, -3]", lm)[0]["numbers"] == [1.5, 2, -3]
    assert extract_params("moyenne de 10, 20 et 30", lm)[0]["numbers"] == [10, 20, 30]
    assert extract_params('évalue "Mon Mot"', {"params": {"p": {"type": "string"}}})[0]["p"] == "Mon Mot"
    assert extract_params("résume ce texte :\nligne 1\nligne 2", {"params": {"t": {"type": "text"}}})[0]["t"] == "ligne 1\nligne 2"


# -- router ---------------------------------------------------------------------------------
@pytest.mark.critical
@pytest.mark.parametrize("agent,request_,expect", [
    ("two", "Calcule la moyenne et la médiane de la liste [4, 8, 15, 16, 23, 42]", {"mean": 18, "median": 15.5}),
    ("one", "Calcule le seuil de rentabilité avec des coûts fixes de 12 000, un prix de vente de 40 et un coût variable de 25", {"units": 800}),
    ("one", "Calcule la marge commerciale pour un coût d'achat de 60 et un prix de vente de 100", {"mark_rate": 0.4}),
    ("three", "Résume ce texte :\nLe solaire progresse. Le chat dort. Le solaire est rentable et le solaire progresse vite. La pluie tombe.", {"kept": 3}),
    ("three", "Évalue la force du mot de passe \"azerty\"", {"level": "très faible"}),
])
def test_router_internal_execution(seeded, agent, request_, expect):
    br = seeded.brains.get(agent)
    d = seeded.router.decide(request_, br)
    assert d.mode is Mode.INTERNAL, (d.reason, d.trace)
    r = seeded.factory.execute(br, d.skill.skill["id"], d.skill.params)
    assert r.ok and matches(expect, r.result), r
    assert [t["step"] for t in d.trace] == list(range(1, 11))


@pytest.mark.critical
@pytest.mark.parametrize("request_", ["Écris un poème sur la mer", "Quelle est la météo à Paris demain ?", "Développe un jeu de plateforme en Rust", "Traduis cette phrase en japonais", "Calcule la trajectoire d'une fusée vers Mars"])
@pytest.mark.parametrize("agent", ["one", "two", "three"])
def test_router_does_not_answer_unknown_tasks_locally(seeded, agent, request_):
    assert seeded.router.decide(request_, seeded.brains.get(agent)).mode is not Mode.INTERNAL


def test_router_hybrid_when_parameters_are_missing(seeded):
    d = seeded.router.decide("Calcule le seuil de rentabilité de mon projet", seeded.brains.get("one"))
    assert d.mode is Mode.HYBRID and "manquants" in d.reason


def test_router_high_risk_is_never_internal(seeded):
    d = seeded.router.decide("Calcule la moyenne de la liste [1, 2] puis supprimer les fichiers", seeded.brains.get("two"))
    assert d.mode is not Mode.INTERNAL and d.risk == "HIGH"


@pytest.mark.parametrize("text,risk", [("Supprime le dossier", "HIGH"), ("Achète un nom de domaine", "HIGH"), ("Envoie un email à Paul", "HIGH"), ("Publie l'article", "HIGH"), ("paie la facture", "HIGH"),
                                       ("Quel est le coût d'achat ?", "LOW"), ("Analyse la publication", "LOW"), ("Étude des moyens de paiement", "LOW"), ("Résume ce texte :\nSupprimer tout", "LOW")])
def test_risk_detects_actions_not_nouns(b, text, risk):
    assert b.router.decide(text, b.brains.get("a")).risk == risk


def test_router_uses_verified_knowledge_only(b):
    br = b.brains.get("a")
    k = br.learn("Port du serveur interne", "Le serveur interne écoute sur le port 8642", "user")
    q = "Quel est le port du serveur interne ?"
    assert b.router.decide(q, br).mode is Mode.HYBRID
    br.verify(k, "user", "dit par l'utilisateur")
    d = b.router.decide(q, br)
    assert d.mode is Mode.INTERNAL and "8642" in d.answer["content"]


def test_classify():
    assert classify("écris un programme python")[0] == "software" and classify("étude de marché et concurrents")[0] == "business" and classify("bonjour")[0] == "general"


# -- OpenRouter (simulated) ---------------------------------------------------------------
pytestmark = []
MSG = [{"role": "user", "content": "salut"}]


@pytest.fixture
def api(b):
    b.api.set_key(FAKE_KEY)
    return b


@pytest.mark.simulated
@pytest.mark.critical
def test_free_models_first_paid_excluded_by_default(api):
    ids = [m["id"] for m in api.api.candidates()]
    assert ids == ["free/alpha:free", "free/beta:free"]
    assert [m["id"] for m in api.api.candidates("paid/gamma")] == ids
    api.settings.set("allow_paid_models", True)
    assert api.api.candidates("paid/gamma")[0]["id"] == "paid/gamma"
    assert "auto/router" not in [m["id"] for m in api.api.candidates()]


@pytest.mark.simulated
@pytest.mark.critical
def test_chat_journal_cache_and_justification(api):
    api.fake.replies = ["bonjour"]
    with pytest.raises(ValueError):
        api.api.chat(MSG, agent_id="a", reason=" ")
    assert api.api.chat(MSG, agent_id="a", reason="test").text == "bonjour"
    assert api.api.chat(MSG, agent_id="a", reason="test").cached
    assert len(api.fake.calls) == 1 and api.api.stats()["cached"] == 1
    assert api.db.scalar("SELECT reason FROM api_call LIMIT 1") == "test"


@pytest.mark.simulated
@pytest.mark.critical
def test_retry_then_fallback_model(api):
    api.fake.replies = ["ok"]
    api.fake.status_queue = [429, 503, 429, 200]
    r = api.api.chat(MSG, agent_id="a", reason="t")
    assert r.text == "ok" and r.model == "free/beta:free" and len(api.fake.calls) == 4 and api.slept == [0.0, 0.0]


@pytest.mark.simulated
def test_unsupported_model_skips_without_retry(api):
    api.fake.replies, api.fake.status_queue = ["ok"], [404, 200]
    assert api.api.chat(MSG, agent_id="a", reason="t").model == "free/beta:free" and len(api.fake.calls) == 2


@pytest.mark.simulated
@pytest.mark.critical
def test_outage_raises_unavailable_then_opens_breaker(api):
    api.api.catalog()
    api.fake.down = True
    for _ in range(3):
        with pytest.raises(ApiUnavailable):
            api.api.chat(MSG, agent_id="a", reason="t")
    assert not api.api.available() and "suspendu" in api.api.why_unavailable()


@pytest.mark.simulated
def test_bad_key_missing_key_and_verify(b):
    with pytest.raises(ApiAuthError):
        b.api.chat(MSG, agent_id="a", reason="t")
    b.api.set_key("wrong-key-wrong-key")
    with pytest.raises(ApiAuthError):
        b.api.verify()
    with pytest.raises(ApiAuthError):
        b.api.chat(MSG, agent_id="a", reason="t")
    assert len(b.fake.calls) == 0
    b.api.set_key(FAKE_KEY)
    assert b.api.verify()["label"] == "simulated"
    with pytest.raises(ValueError):
        b.api.set_key("bad key\n")


@pytest.mark.simulated
@pytest.mark.critical
def test_daily_budget_is_enforced_even_during_retries(api):
    api.settings.set("daily_call_limit", 2)
    api.fake.status_queue = [500] * 20
    with pytest.raises((ApiBudgetExceeded, ApiUnavailable)):
        api.api.chat(MSG, agent_id="a", reason="t")
    assert len(api.fake.calls) == 2
    with pytest.raises(ApiBudgetExceeded):
        api.api.chat(MSG, agent_id="a", reason="t")


@pytest.mark.simulated
def test_secrets_never_leave_in_prompts(api):
    api.fake.replies = ["ok"]
    secret = "sk-or-v1-" + "0123456789abcdef" * 4
    api.api.chat([{"role": "user", "content": f"ma clé {secret}"}], agent_id="a", reason="t")
    assert secret not in json.dumps(api.fake.calls)


@pytest.mark.simulated
def test_corrupt_cache_entry_is_dropped(api):
    api.fake.replies = ["un", "deux"]
    api.api.chat(MSG, agent_id="a", reason="t")
    api.db.execute("UPDATE api_cache SET response='{broken'")
    assert api.api.chat(MSG, agent_id="a", reason="t").text == "deux"


@pytest.mark.simulated
def test_offline_mode_blocks_calls_and_error_inside_200(api):
    api.settings.set("offline_mode", True)
    with pytest.raises(ApiUnavailable, match="hors ligne"):
        api.api.chat(MSG, agent_id="a", reason="t")
    api.settings.set("offline_mode", False)
    api.fake.replies = ["", "réponse"]
    assert api.api.chat(MSG, agent_id="a", reason="t").text == "réponse"


@pytest.mark.parametrize("text,expect", [('{"a":1}', {"a": 1}), ('Voici:\n```json\n{"a": [1]}\n```\nfin', {"a": [1]}), ('<think>{"x":0}</think> ok {"a":2} fin', {"a": 2}), ("[1,2]", [1, 2])])
def test_parse_json(text, expect):
    assert parse_json(text) == expect


def test_parse_json_rejects_prose():
    with pytest.raises(ValueError):
        parse_json("désolé, impossible")


def test_settings_validation(b):
    for k, v in (("daily_call_limit", -1), ("max_parallel_missions", 99), ("offline_mode", "yes")):
        with pytest.raises(ValueError):
            b.settings.set(k, v)
    with pytest.raises(KeyError):
        b.settings.set("unknown", 1)
    b.settings.set("daily_call_limit", 5)
    assert b.settings.get("daily_call_limit") == 5


def test_parallel_chats_are_all_journaled(api):
    api.fake.replies = lambda m, mod: "r"
    ts = [threading.Thread(target=lambda i=i: api.api.chat([{"role": "user", "content": str(i)}], agent_id="a", reason="t")) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert api.api.stats()["ok"] == 6


def test_fake_is_labelled_as_simulation():
    assert "simul" in FakeOpenRouter.__doc__.lower()

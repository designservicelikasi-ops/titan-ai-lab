from html.parser import HTMLParser


class Audit(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = self.lang = self.viewport = self.description = False
        self.h1 = self.images_without_alt = self.inputs_without_label = 0
        self.labels, self.inputs = set(), []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.lang = bool(a.get("lang"))
        elif tag == "title":
            self.title = True
        elif tag == "meta":
            self.viewport |= a.get("name") == "viewport"
            self.description |= a.get("name") == "description"
        elif tag == "h1":
            self.h1 += 1
        elif tag == "img" and "alt" not in a:
            self.images_without_alt += 1
        elif tag == "label" and a.get("for"):
            self.labels.add(a["for"])
        elif tag == "input" and a.get("type") not in ("hidden", "submit", "button"):
            self.inputs.append((a.get("id"), a.get("aria-label")))


def run(p):
    x = Audit()
    x.feed(p["html"])
    issues = []
    for ok, msg in ((x.title, "balise title absente"), (x.lang, "attribut lang absent"), (x.viewport, "meta viewport absente"), (x.description, "meta description absente"), (x.h1 == 1, "%d balise(s) h1 au lieu d'une" % x.h1)):
        if not ok:
            issues.append(msg)
    if x.images_without_alt:
        issues.append("%d image(s) sans alt" % x.images_without_alt)
    n = sum(1 for i, aria in x.inputs if not aria and i not in x.labels)
    if n:
        issues.append("%d champ(s) sans label" % n)
    return {"issues": issues, "score": max(0, 100 - 12 * len(issues))}

import tomllib


def run(p):
    data = tomllib.loads(p["content"])
    pkg = data.get("package", {})
    deps, loose = {}, []
    for section in ("dependencies", "dev-dependencies", "build-dependencies"):
        for name, spec in data.get(section, {}).items():
            version = spec if isinstance(spec, str) else spec.get("version")
            deps[name] = version
            if version in (None, "*"):
                loose.append(name)
    return {"name": pkg.get("name"), "version": pkg.get("version"), "edition": pkg.get("edition"), "dependencies": deps, "unpinned": sorted(loose), "has_lto": data.get("profile", {}).get("release", {}).get("lto", False)}

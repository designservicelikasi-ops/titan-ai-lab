GROUPS = {"Documents": "pdf doc docx odt txt md rtf", "Tableurs": "xls xlsx csv ods", "Presentations": "ppt pptx odp", "Images": "png jpg jpeg gif webp svg bmp",
          "Videos": "mp4 mov mkv avi webm", "Audio": "mp3 wav flac m4a ogg", "Archives": "zip rar 7z tar gz", "Code": "py rs js ts html css json toml yaml yml sql"}
INDEX = {ext: g for g, exts in GROUPS.items() for ext in exts.split()}


def run(p):
    plan = {}
    for f in p["files"]:
        ext = f.rsplit(".", 1)[1].lower() if "." in f.strip(".") else ""
        plan.setdefault(INDEX.get(ext, "Autres"), []).append(f)
    return {"plan": {k: sorted(v) for k, v in sorted(plan.items())}, "total": len(p["files"])}

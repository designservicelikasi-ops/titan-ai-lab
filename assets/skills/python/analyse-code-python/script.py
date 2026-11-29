import ast

BRANCH = (ast.If, ast.For, ast.While, ast.ExceptHandler, ast.IfExp, ast.comprehension, ast.Assert)


def complexity(node):
    total = 1
    for n in ast.walk(node):
        if isinstance(n, BRANCH):
            total += 1
        elif isinstance(n, ast.BoolOp):
            total += len(n.values) - 1
    return total


def run(p):
    try:
        tree = ast.parse(p["code"])
    except SyntaxError as e:
        return {"valid": False, "error": e.msg, "line": e.lineno}
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    imports = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            imports |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            imports.add(n.module or ".")
    return {"valid": True, "lines": len(p["code"].splitlines()), "functions": [{"name": f.name, "line": f.lineno, "complexity": complexity(f), "documented": ast.get_docstring(f) is not None} for f in funcs],
            "classes": [n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)], "imports": sorted(imports)}

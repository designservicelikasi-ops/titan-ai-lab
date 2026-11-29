import math


def run(p):
    fixed, price, variable = float(p["fixed"]), float(p["price"]), float(p["variable"])
    if min(fixed, price, variable) < 0:
        raise ValueError("valeurs négatives")
    margin = price - variable
    if margin <= 0:
        return {"reachable": False, "unit_margin": margin, "reason": "la marge unitaire est nulle ou négative"}
    units = math.ceil(round(fixed / margin, 9))
    return {"reachable": True, "unit_margin": margin, "margin_rate": margin / price, "units": units, "revenue": units * price}

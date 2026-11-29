def run(p):
    cost, price = float(p["cost"]), float(p["price"])
    if cost <= 0 or price <= 0:
        raise ValueError("coût et prix doivent être positifs")
    m = price - cost
    return {"margin": round(m, 4), "margin_rate": round(m / cost, 4), "mark_rate": round(m / price, 4)}

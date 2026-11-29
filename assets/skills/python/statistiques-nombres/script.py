import statistics


def run(p):
    n = p["numbers"]
    if not n:
        raise ValueError("liste vide")
    return {"count": len(n), "sum": sum(n), "mean": statistics.fmean(n), "median": statistics.median(n),
            "min": min(n), "max": max(n), "stdev": statistics.stdev(n) if len(n) > 1 else 0.0}

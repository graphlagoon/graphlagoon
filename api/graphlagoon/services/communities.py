"""Communities of a case graph, for the agent's run_analysis kind "communities"."""


def label_propagation(nodes: list[str], edges: list[tuple[str, str]], rounds: int = 20) -> list[list[str]]:
    """Communities of an undirected graph by label propagation (deterministic:
    nodes visited in sorted order, ties broken by the smallest label)."""
    label = {n: n for n in nodes}
    neighbours: dict[str, list[str]] = {n: [] for n in nodes}
    for a, b in edges:
        if a in neighbours and b in neighbours and a != b:
            neighbours[a].append(b)
            neighbours[b].append(a)
    for _ in range(rounds):
        changed = False
        for n in sorted(nodes):
            if not neighbours[n]:
                continue
            counts: dict[str, int] = {}
            for m in neighbours[n]:
                counts[label[m]] = counts.get(label[m], 0) + 1
            best = min(counts, key=lambda lab: (-counts[lab], lab))
            if best != label[n]:
                label[n], changed = best, True
        if not changed:
            break
    groups: dict[str, list[str]] = {}
    for n in nodes:
        groups.setdefault(label[n], []).append(n)
    return sorted((sorted(m) for m in groups.values()), key=lambda m: (-len(m), m[0]))

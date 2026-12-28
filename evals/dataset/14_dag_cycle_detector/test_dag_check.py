from dag_check import has_cycle


def test_diamond_dag_is_acyclic():
    # A -> B, A -> C, B -> D, C -> D (valid DAG, NOT a cycle)
    diamond = {"A": ["B", "C"], "B": ["D"], "C": ["D"], "D": []}
    assert has_cycle(diamond) is False


def test_detects_disconnected_component_cycle():
    graph = {
        "A": ["B"],
        "B": [],
        "X": ["Y"],
        "Y": ["Z"],
        "Z": ["X"],
    }
    assert has_cycle(graph) is True

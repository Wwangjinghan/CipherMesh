def build_graph():
    from .graph import build_graph as _build
    return _build()


def run_pipeline(**kwargs):
    from .graph import run_pipeline as _run
    return _run(**kwargs)


__all__ = ["build_graph", "run_pipeline"]

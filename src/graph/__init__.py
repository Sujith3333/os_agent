from .state import AgentState, StepResult

def __getattr__(name: str):
    if name in ("agent_graph", "build_graph"):
        from .graph import agent_graph, build_graph

        return agent_graph if name == "agent_graph" else build_graph
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = ["AgentState", "StepResult", "agent_graph", "build_graph"]

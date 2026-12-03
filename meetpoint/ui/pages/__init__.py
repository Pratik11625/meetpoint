"""One module per screen. Each has a render(ctx) function."""
from importlib import import_module

_MODULES = {
    "home": "home", "create": "create", "join": "join", "lobby": "lobby", "trip": "trip",
    "result": "result", "method": "method", "nearby": "nearby", "vote": "vote",
    "directions": "directions", "group": "group", "split": "split",
}


def render(page: str, ctx) -> None:
    module = import_module(f"{__name__}.{_MODULES.get(page, 'home')}")
    module.render(ctx)

"""Plan routes for one tenant using its database data (used by main.py and app.py)."""

from ..pipeline import run_pipeline
from .repo import (DbPreferenceCache, load_planning_data, save_coordinates, save_plan,
                   tenant_config)
from .session import tenant_session


def plan_for_tenant(tenant_id, base_cfg: dict, fresh: bool = False, save: bool = True,
                    overrides: dict | None = None):
    """Returns (PipelineResult, cfg used). Saves Gemini answers, coordinates and the plan."""
    with tenant_session(tenant_id) as s:
        cfg = {**tenant_config(s, base_cfg), **(overrides or {})}
        orders, replies, coords = load_planning_data(s)
        if not orders:
            raise RuntimeError("This business has no open orders yet. Upload an orders sheet first.")
        result = run_pipeline(cfg, fresh=fresh, orders=orders, replies=replies,
                              cache=DbPreferenceCache(s), known_coords=coords)
        save_coordinates(s, {result.orders[o].address: c for o, c in result.coords.items()})
        if save:
            save_plan(s, result, cfg)
    return result, cfg

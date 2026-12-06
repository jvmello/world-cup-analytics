from __future__ import annotations

import io
from typing import Any

import matplotlib

matplotlib.use("Agg")

from matplotlib import pyplot as plt  # noqa: E402  (must follow matplotlib.use)
from mplsoccer import Pitch  # noqa: E402

# Same dark theme this app's own CSS uses by default (`--bg`/`--line`/`--ink`
# in webapp/static/styles.css) — a static image can't follow the viewer's
# light/dark toggle, so it's rendered once against the site's default look
# rather than adapting live (StatsBomb parity redesign, phase E5).
_BG = "#10110f"
_LINE = "#343530"
_INK = "#f4f2e9"
_HOME_CMAP = "YlOrRd"
_AWAY_CMAP = "PuBuGn"


def render_pressure_map_png(home_team: str | None, away_team: str | None, pressures: list[dict[str, Any]]) -> bytes:
    """One PNG, two side-by-side StatsBomb-orientation pitches (home/away),
    each a KDE density of that team's own `Pressure` events — the reference
    Aula_Cbf dashboard's own pressure map, reproduced with mplsoccer/seaborn
    (via `Pitch.kdeplot`) instead of the app's earlier native-SVG opacity
    grid (explicit user decision to revert to a real generated image for
    visual parity). Not mirrored for either side — StatsBomb already
    records each event from the acting team's own attacking direction, so
    "high x" already means "pressing high up the pitch" on each team's own
    panel (same reasoning the retired SVG version documented)."""
    pitch = Pitch(pitch_type="statsbomb", pitch_color=_BG, line_color=_LINE, line_zorder=2)
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), facecolor=_BG)
    for team, cmap, ax in ((home_team, _HOME_CMAP, axes[0]), (away_team, _AWAY_CMAP, axes[1])):
        pitch.draw(ax=ax)
        ax.set_facecolor(_BG)
        team_points = [p for p in pressures if p.get("team_name") == team]
        # No title inside the image: the team name (translated to pt-BR) and the pressure count are HTML captions in
        # the page (webapp/static/app.js `pressureMapImage`) — the PNG used to print the raw English name, and its
        # text shrank to ~4 px on phones.
        if len(team_points) >= 2:
            pitch.kdeplot(
                [p["x"] for p in team_points],
                [p["y"] for p in team_points],
                ax=ax,
                cmap=cmap,
                fill=True,
                levels=40,
                thresh=0.02,
                alpha=0.85,
                zorder=1,
            )
        else:
            ax.text(60, 40, "Pressões insuficientes", color=_INK, ha="center", va="center", fontsize=11)
    fig.patch.set_facecolor(_BG)
    fig.tight_layout()
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=120, facecolor=_BG)
    plt.close(fig)
    return buffer.getvalue()

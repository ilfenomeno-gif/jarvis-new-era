"""UI color palette, dynamic accent shifting, and widget re-theming."""

from __future__ import annotations

import colorsys

from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication


class C:
    BG        = "#00060a"
    PANEL     = "#010d14"
    PANEL2    = "#010f18"
    BORDER    = "#0d3347"
    BORDER_B  = "#1a5c7a"
    BORDER_A  = "#0f4060"
    PRI       = "#00d4ff"
    PRI_DIM   = "#007a99"
    PRI_GHO   = "#001f2e"
    ACC       = "#ff6b00"
    ACC2      = "#ffcc00"
    GREEN     = "#00ff88"
    GREEN_D   = "#00aa55"
    RED       = "#ff3355"
    MUTED_C   = "#ff3366"
    TEXT      = "#8ffcff"
    TEXT_DIM  = "#3a8a9a"
    TEXT_MED  = "#5ab8cc"
    WHITE     = "#d8f8ff"
    DARK      = "#000d14"
    BAR_BG    = "#011520"


_HUE_LINKED = (
    "BG", "PANEL", "PANEL2", "BORDER", "BORDER_B", "BORDER_A",
    "PRI", "PRI_DIM", "PRI_GHO", "TEXT", "TEXT_DIM", "TEXT_MED",
    "WHITE", "DARK", "BAR_BG",
)
_PALETTE_DEFAULTS: dict[str, str] = {k: getattr(C, k) for k in _HUE_LINKED}

DEFAULT_UI_COLOR = _PALETTE_DEFAULTS["PRI"]


def _hex_to_hsv(hex_str: str) -> tuple[float, float, float]:
    r = int(hex_str[1:3], 16) / 255
    g = int(hex_str[3:5], 16) / 255
    b = int(hex_str[5:7], 16) / 255
    return colorsys.rgb_to_hsv(r, g, b)


def apply_ui_accent(accent_hex: str) -> bool:
    """Shift all cyan-family palette tokens around the chosen accent hue."""
    accent_hex = (accent_hex or "").strip().lower()
    if not (accent_hex.startswith("#") and len(accent_hex) == 7):
        return False
    try:
        int(accent_hex[1:], 16)
    except ValueError:
        return False

    base_h = _hex_to_hsv(_PALETTE_DEFAULTS["PRI"])[0]
    acc_h, acc_s, _ = _hex_to_hsv(accent_hex)
    dh = acc_h - base_h
    grey = acc_s < 0.08

    for key, hex0 in _PALETTE_DEFAULTS.items():
        h, s, v = _hex_to_hsv(hex0)
        if grey:
            s *= 0.15
        r, g, b = colorsys.hsv_to_rgb((h + dh) % 1.0, s, v)
        setattr(
            C,
            key,
            f"#{int(r * 255 + 0.5):02x}{int(g * 255 + 0.5):02x}{int(b * 255 + 0.5):02x}",
        )
    return True


def reset_ui_accent() -> None:
    """Restore all hue-linked palette tokens on C to their exact defaults."""
    for key, hex_val in _PALETTE_DEFAULTS.items():
        setattr(C, key, hex_val)


def current_palette() -> dict[str, str]:
    """Return an immediate copy of the hue-linked colors on C."""
    return {k: getattr(C, k) for k in _HUE_LINKED}


def retheme_all_widgets(old: dict[str, str], new: dict[str, str]) -> None:
    """Replace old palette hex strings across every live widget stylesheet."""
    mapping = {
        old[k].lower(): new[k].lower()
        for k in old
        if old[k].lower() != new.get(k, old[k]).lower()
    }
    if not mapping:
        return
    app = QApplication.instance()
    if app is None:
        return
    for widget in app.allWidgets():
        try:
            stylesheet = widget.styleSheet()
            if stylesheet:
                updated = stylesheet
                for old_col, new_col in mapping.items():
                    if old_col in updated:
                        updated = updated.replace(old_col, new_col)
                if updated != stylesheet:
                    widget.setStyleSheet(updated)
            widget.update()
        except Exception:
            pass


def qcol(hex_str: str, alpha: int = 255) -> QColor:
    """Build a QColor from a hex string and optional alpha channel."""
    color = QColor(hex_str)
    color.setAlpha(alpha)
    return color

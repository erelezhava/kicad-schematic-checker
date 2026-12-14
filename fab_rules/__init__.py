"""Fabrication design rules for KiCad 10 from rule layers: a fab profile (fabs/*.json, JLCPCB
included), an optional design class (classes/, IPC Class 2/3) and house rules (house/)."""

from .generator import render, render_file
from .layers import available_fabs, load_rules
from .profile import Profile, load_capabilities

__all__ = ["Profile", "available_fabs", "load_capabilities", "load_rules", "render", "render_file"]

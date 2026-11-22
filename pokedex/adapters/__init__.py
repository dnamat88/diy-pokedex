"""Real adapters: the thin layer between the ports and the hardware or network.

Only modules in this package may import Pi-only or heavy libraries, and only
inside functions, never at module level (ruff rules TID251 and TID253). An
adapter holds no logic: CI cannot test it, so anything worth testing belongs in
the core.
"""

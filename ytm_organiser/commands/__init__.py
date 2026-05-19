"""CLI sub-command modules.

Each module exposes a :class:`typer.Typer` named ``app`` which is mounted as
a sub-command in :mod:`ytm_organiser._commands`. Keeping each command in its
own file scales better than a single monolithic ``cli.py`` once flag surface
grows.
"""

# Modified for Droid ASC MCP; see bundled PROVENANCE.md.
"""Logging"""

from logging import Logger, basicConfig, getLogger

if not getLogger().handlers:
    from rich.console import Console
    from rich.logging import RichHandler

    basicConfig(
        level='INFO',
        format="%(message)s",
        datefmt="[%Y-%m-%dT%H:%M:%S]",
        handlers=[RichHandler(console=Console(stderr=True))],
    )

LOGGER: Logger = getLogger('axml')

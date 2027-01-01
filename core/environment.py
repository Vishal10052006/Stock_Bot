"""Central environment configuration loading for STOCK_BOT.

Ensures .env is loaded safely without overriding existing environment variables
and without scattering load_dotenv calls across the codebase.
"""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_environment(
    env_file: Path | str | None = None,
    *,
    override: bool = False,
) -> bool:
    """Load environment variables from a .env file if available.

    Args:
        env_file: Path to the .env file. Defaults to REPO_ROOT / ".env"
                  or STOCK_BOT_ENV_FILE environment variable if set.
        override: If False (default), existing environment variables take precedence.

    Returns:
        True if the environment file was found and loaded, False otherwise.
    """
    try:
        from dotenv import load_dotenv
    except ImportError:
        return False

    if env_file is not None:
        target = Path(env_file).expanduser().resolve()
    elif "STOCK_BOT_ENV_FILE" in os.environ:
        target = Path(os.environ["STOCK_BOT_ENV_FILE"]).expanduser().resolve()
    else:
        target = REPO_ROOT / ".env"

    if target.is_file():
        return load_dotenv(dotenv_path=target, override=override)
    return False


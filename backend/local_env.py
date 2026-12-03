"""Load keys for local development from a git-ignored backend/.env file.

Real environment variables always win, so Render's settings are never
overridden; on Render there is no .env file and this does nothing.
"""

from pathlib import Path

from dotenv import load_dotenv

ENV_FILE = Path(__file__).with_name(".env")


def load_local_env(path=ENV_FILE):
    """Copy values from `path` into os.environ unless already set. Returns True if the file was found."""
    return load_dotenv(path, override=False)
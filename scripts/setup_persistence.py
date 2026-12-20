"""Create the checkpointer and Store tables in the database (idempotent). Run once per database.

uv run python scripts/setup_persistence.py
"""

from dupla_entrada.config import settings
from dupla_entrada.graph.persist import persistence

if __name__ == "__main__":
    with persistence(settings.database_url, setup=True):
        print("checkpointer and store tables are ready")

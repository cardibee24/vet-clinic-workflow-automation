from app.db.base_class import Base
from app.models import *  # noqa: F401,F403  (importing registers every model on Base.metadata)

__all__ = ["Base"]

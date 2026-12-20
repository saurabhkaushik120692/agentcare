"""SQLAlchemy table classes. No business logic beyond small helpers.

Every model is imported here. Importing the package registers all tables on
Base.metadata, which is what Alembic compares with the database. A model missing
from this file looks "deleted" to autogenerate.
"""

from app.models.user import Role, User

__all__ = ["Role", "User"]

"""What the auth service hands back to the web layer."""

from pydantic import BaseModel, ConfigDict

from app.core.permissions import Perm, has_perm
from app.models import Role


class CurrentSession(BaseModel):
    """The signed-in user behind a request, as the web layer needs it.

    A plain DTO, not the ORM objects: nothing here can trigger a database query, and
    the web layer (later a React API, or an agent) sees only these fields.
    """

    # frozen: read-only after creation, like the RequestContext built from it.
    model_config = ConfigDict(frozen=True)

    user_id: int
    role: Role
    full_name: str
    # Put into every form and compared on every POST (CSRF synchronizer token).
    csrf_token: str

    def can(self, perm: Perm) -> bool:
        """For templates: show a link only to users who may open it."""
        return has_perm(self.role, perm)


class LoginResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    # The raw cookie value. The only moment it exists: the database keeps its hash.
    session_token: str
    session: CurrentSession

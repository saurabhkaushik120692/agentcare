"""Who is doing what: the context passed into every service (ADR 0004).

Like a scoped ICurrentUser in .NET, but passed explicitly: a service receives it in
its constructor, `Service(db, ctx)`, instead of reading a hidden global. The web layer
builds it from the session cookie; a background job or a phase 2 agent builds it by
hand, so the same service code works with or without an HTTP request.
"""

from dataclasses import dataclass

from app.core.errors import PermissionDenied
from app.core.permissions import Perm, has_perm
from app.models import Role


@dataclass(frozen=True, slots=True)
class Actor:
    """The signed-in user, reduced to what permission and ownership checks need."""

    user_id: int
    role: Role

    def can(self, perm: Perm) -> bool:
        return has_perm(self.role, perm)


@dataclass(frozen=True, slots=True)
class RequestContext:
    # None for anonymous requests (the login page, self-registration).
    actor: Actor | None
    # Ties a service's log lines and audit events to the request that caused them.
    # None outside HTTP requests, e.g. in a background job.
    request_id: str | None = None

    def require(self, perm: Perm) -> Actor:
        """Return the actor if they have `perm`, otherwise raise PermissionDenied.

        The routes check permissions too (require_perm in app/web/deps.py). Checking in
        the service as well protects callers that have no route, such as the agents in
        phase 2.
        """
        if self.actor is None or not self.actor.can(perm):
            raise PermissionDenied()
        return self.actor

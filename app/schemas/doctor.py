"""What an admin types about a doctor, and what the service hands back."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field

from app.schemas.department import DepartmentView
from app.schemas.text import tidy_line


def _tidy_name(value: str) -> str:
    name = tidy_line(value, "The name")
    if not name:
        raise ValueError("Enter the doctor's name.")
    return name


def _require_choice(value: object) -> object:
    # The list's "Choose..." option sends an empty text.
    if value == "":
        raise ValueError("Choose a department.")
    return value


class DoctorForm(BaseModel):
    """The form for a new doctor and for changing one."""

    model_config = ConfigDict(frozen=True)

    full_name: Annotated[str, Field(max_length=200), AfterValidator(_tidy_name)]
    # BeforeValidator runs on the raw text, before pydantic turns "3" into 3. After that it
    # would be too late: "" is not a number, and pydantic's own message doesn't help anyone.
    # The limits are those of an id: see RowId in app/web/deps.py.
    department_id: Annotated[int, Field(ge=1, le=2**63 - 1), BeforeValidator(_require_choice)]


class DoctorView(BaseModel):
    """A doctor as the pages show them."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: int
    full_name: str
    # Read from Doctor.department, so the query must have loaded it.
    department: DepartmentView
    is_active: bool

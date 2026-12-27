"""What an admin types about a department, and what the service hands back."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.schemas.text import tidy_line


def _tidy_name(value: str) -> str:
    name = tidy_line(value, "The name")
    if not name:
        raise ValueError("Enter the department's name.")
    return name


def _tidy_description(value: str | None) -> str | None:
    # An empty box means "no description". Store that one way only: None, never "".
    return tidy_line(value or "", "The description") or None


class DepartmentForm(BaseModel):
    """The form for a new department and for changing one."""

    model_config = ConfigDict(frozen=True)

    name: Annotated[str, Field(max_length=100), AfterValidator(_tidy_name)]
    description: Annotated[str | None, Field(max_length=300), AfterValidator(_tidy_description)] = (
        None
    )


class DepartmentView(BaseModel):
    """A department as the pages show it."""

    # from_attributes: model_validate() may read a Department row, not only a dict.
    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: int
    name: str
    description: str | None
    is_active: bool

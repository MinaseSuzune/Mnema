from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Id = Annotated[int, Field(ge=1, le=2**63 - 1)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
Source = Annotated[str, StringConstraints(strip_whitespace=True, max_length=6000)]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Kind = Literal['note', 'decision']
State = Literal['current', 'pending', 'past', 'rejected']


class Form(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Project(Form):
    name: Name


class ProjectEdit(Form):
    revision: Id
    name: Name | None = None
    archived: bool | None = None

    @model_validator(mode='after')
    def require_change(self):
        if self.name is None and self.archived is None:
            raise ValueError('请提供项目名称或归档状态。')
        return self


class Entry(Form):
    kind: Kind
    title: Title
    body: Body
    reason: Reason = ''
    source: Source = ''
    replaces: Id | None = None


class Edit(Form):
    revision: Id
    title: Title
    body: Body
    reason: Reason | None = None
    source: Source | None = None


class Review(Form):
    revision: Id
    approve: bool


class Discussion(Form):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2600)]


class Ask(Form):
    question: Question
    history: bool = False

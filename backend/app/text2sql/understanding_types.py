from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints


class ChoiceBase(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


ChoiceText = Annotated[str, StringConstraints(max_length=120)]

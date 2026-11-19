"""Typed model choices are capabilities for one active source, never SQL grants."""
from dataclasses import dataclass
from typing import Annotated

from pydantic import Field

from app.text2sql.understanding_types import ChoiceBase, ChoiceText


class CodeChoice(ChoiceBase):
    column: ChoiceText
    code: ChoiceText


class ClarifyOption(ChoiceBase):
    label_fa: ChoiceText
    source: ChoiceText
    interpretation_fa: Annotated[str, Field(max_length=600)]
    columns: Annotated[list[ChoiceText], Field(max_length=30)]
    filters: Annotated[list[CodeChoice], Field(max_length=10)]
    sources: Annotated[list[ChoiceText], Field(max_length=6)] = Field(default_factory=list)
    period: ChoiceText = ""


@dataclass(frozen=True)
class ModelChoice:
    question: str
    option: ClarifyOption


def checked_sources(option, installation):
    sources = option.sources if not option.source else [option.source]
    if not sources or len(sources) != len(set(sources)):
        return ()
    for key in sources:
        spec = installation.sources.get(key)
        if not spec or spec.get("parent_required"):
            return ()
        if any(name not in spec["columns"] for name in option.columns):
            return ()
        if any(item.column not in spec["columns"] or item.code not in spec.get("codes", {}).get(item.column, {})
               for item in option.filters):
            return ()
    return tuple(sources)

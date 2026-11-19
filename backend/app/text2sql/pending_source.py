"""One-turn source selection for a report whose population was unspecified."""
from dataclasses import dataclass
from time import monotonic

from app.text2sql.active_answers import active_titles
from app.text2sql.ambiguity_step import AmbiguityChoice, Interpretation
from app.text2sql.engine import question_bounds
from app.text2sql.understanding import safe_text


def title_key(value):
    return "".join(value.translate(str.maketrans("يك", "یک")).replace("\u200c", "").split()).casefold()


@dataclass(frozen=True)
class PendingSource:
    question: str
    bounds: tuple
    titles: dict
    created: float
    refinement: object = None

    @classmethod
    def capture(cls, question, installation, refinement=None):
        return cls(question, question_bounds(question), active_titles(installation), monotonic(), refinement)

    def active_titles(self, installation):
        if monotonic() - self.created >= 600:
            return {}
        return {source: title for source, title in active_titles(installation).items() if source in self.titles}

    def needs_one_source(self, message, installation):
        return title_key(message) == "همه" and bool(self.active_titles(installation))

    def choose(self, message, installation, trace):
        key = title_key(message)
        current = self.active_titles(installation)
        selected = [source for source in current if key == title_key(self.titles[source])]
        if len(selected) != 1:
            return None
        trace["pending_source_consumed"] = {"question": safe_text(self.question), "sources": selected,
                                             "bounds": self.bounds}
        return AmbiguityChoice(self.question, tuple(Interpretation(source, current[source]) for source in selected),
                               bounds=self.bounds, pending_source=True, refinement=self.refinement)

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

    def choose(self, message, installation, trace):
        if monotonic() - self.created >= 600:
            return None
        key = title_key(message)
        current = active_titles(installation)
        selected = [source for source, title in self.titles.items()
                    if source in current and (key == title_key(title) or key == "همه")]
        if not selected or (key != "همه" and len(selected) != 1):
            return None
        trace["pending_source_consumed"] = {"question": safe_text(self.question), "sources": selected,
                                             "bounds": self.bounds}
        return AmbiguityChoice(self.question, tuple(Interpretation(source, current[source]) for source in selected),
                               bounds=self.bounds, pending_source=True, refinement=self.refinement)

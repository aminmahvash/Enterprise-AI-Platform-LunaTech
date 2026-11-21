"""File-context decision for RAG.

A selected file is an explicit user instruction to answer from that file.
Therefore every question with one or more selected files must run through
RAG. The prior keyword gate silently sent otherwise-valid file questions to
general chat, so the model never received the retrieved document context and
could respond as if no file existed.
"""

def is_file_relevant(question: str, file_count: int = 0) -> bool:
    """Return True whenever the caller explicitly selected a file.

    ``question`` is intentionally not keyword-filtered: a question such as
    "what is its main conclusion?" is meaningful only in the selected-file
    context even though it contains none of the old Persian keyword list.
    """
    return file_count > 0

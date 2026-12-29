"""Show untrusted text in a pull request comment."""

LIMIT = 240
# Lookalikes can't end a code span or a table cell.
LOOKALIKES = str.maketrans({"`": "′", "|": "¦", "\\": "＼"})


def code_span(text):
    """Keep names and paths inert inside one line, link or table cell."""
    text = " ".join(text.split())
    if len(text) > LIMIT:
        text = text[: LIMIT - 1] + "…"
    return f"`{text.translate(LOOKALIKES)}`"

"""Label audiences and link files. A revision that is only on this machine gets a relative link."""

from urllib.parse import quote

from markdown_code import code_span


class Links:
    def __init__(self, url, local=None):
        self.url, self.local = url, local

    def link(self, label, path, revision, line=None):
        anchor = f"#L{line}" if line else ""
        root = f"{self.url}/blob/{revision}/" if self.url and revision != self.local else ""
        return f"[{code_span(label)}]({root}{quote(path)}{anchor})"


def label(scope):
    return f"Scope {code_span(scope)}"

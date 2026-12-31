"""Print a source or configuration file for Lychee with the web addresses outside its comments blanked out.

The output keeps every line and column, because Lychee reports them.
"""

import ast
import re
import sys
from pathlib import Path

WEB = re.compile(r"https?(?=://)", re.IGNORECASE)
# The formats share these few forms, and no parser covers them all. A mark inside a string can pass for a comment.
# Then Lychee checks one more address and hides no dead link.
COMMENT = re.compile(r"""(?msx)
    <!--.*?-->
  | (?<![^\s;,(){}\[\]])(?: /\*.*?\*/ | \{\#.*?\#\} | // [^\n]* | \#(?![\d{$]) [^\n]* )  # Not "issue #12" or "#{name}"
  | ^[ \t]*(?: ; | --[ \t] ) [^\n]*
""")
DOCUMENTED = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def docstrings(text):
    """Yield the spans of the lines with Python docstrings. Only the parser tells them from other strings."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        # A template or a broken file. Its comments still count.
        return
    starts = [0, *(match.end() for match in re.finditer(r"\r\n?|\n", text)), len(text)]
    for node in ast.walk(tree):
        if isinstance(node, DOCUMENTED) and ast.get_docstring(node, clean=False) is not None:
            yield starts[node.body[0].lineno - 1], starts[node.body[0].end_lineno]


def comments_only(text, *, python):
    kept = bytearray(len(text))
    spans = [match.span() for match in COMMENT.finditer(text)]
    if python:
        spans.extend(docstrings(text))
    for start, end in spans:
        kept[start:end] = b"\1" * (end - start)
    return WEB.sub(lambda match: match[0] if kept[match.start()] else " " * len(match[0]), text)


if __name__ == "__main__":
    path = Path(sys.argv[1])
    source = path.read_bytes().decode(errors="replace")
    script = path.suffix == ".py" or re.match(r"#!.*python", source)
    sys.stdout.buffer.write(comments_only(source, python=script).encode())

"""Rendu Markdown minimal et sûr (tout est échappé ; seuls titres, listes, gras, italique, code, citations, tableaux simples)."""
from __future__ import annotations

import html
import re

_INLINE = [
    (re.compile(r"`([^`]+)`"), r"<code>\1</code>"),
    (re.compile(r"\*\*([^*]+)\*\*"), r"<strong>\1</strong>"),
    (re.compile(r"(?<![\w*])\*([^*\n]+)\*(?!\w)"), r"<em>\1</em>"),
]


def inline(text: str) -> str:
    t = html.escape(text, quote=False)
    for rx, rep in _INLINE:
        t = rx.sub(rep, t)
    return t


def to_html(md: str | None) -> str:
    if not md:
        return ""
    out: list[str] = []
    para: list[str] = []
    lst: str | None = None
    in_code = False
    code: list[str] = []
    table: list[list[str]] = []

    def flush() -> None:
        nonlocal lst, table
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
            para.clear()
        if lst:
            out.append(f"</{lst}>")
            lst = None
        if table:
            head, *body = [r for r in table if not all(re.fullmatch(r":?-{2,}:?", c.strip() or "--") for c in r)] or [[]]
            rows = "".join("<tr>" + "".join(f"<td>{inline(c.strip())}</td>" for c in r) + "</tr>" for r in body)
            out.append("<table><thead><tr>" + "".join(f"<th>{inline(c.strip())}</th>" for c in head) + f"</tr></thead><tbody>{rows}</tbody></table>")
            table = []

    for line in md.splitlines():
        if line.strip().startswith("```"):
            if in_code:
                out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
                code, in_code = [], False
            else:
                flush()
                in_code = True
            continue
        if in_code:
            code.append(line)
            continue
        s = line.strip()
        if not s:
            flush()
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", s)
        if m:
            flush()
            n = len(m.group(1)) + 1
            out.append(f"<h{n}>{inline(m.group(2))}</h{n}>")
            continue
        if s.startswith("|") and s.endswith("|"):
            if para or lst:
                flush()
            table.append(s.strip("|").split("|"))
            continue
        m = re.match(r"^([-*]|\d+\.)\s+(.*)", s)
        if m:
            kind = "ol" if m.group(1)[0].isdigit() else "ul"
            if para:
                out.append("<p>" + inline(" ".join(para)) + "</p>")
                para.clear()
            if lst != kind:
                if lst:
                    out.append(f"</{lst}>")
                out.append(f"<{kind}>")
                lst = kind
            out.append(f"<li>{inline(m.group(2))}</li>")
            continue
        if s.startswith(">"):
            flush()
            out.append(f"<blockquote>{inline(s.lstrip('> '))}</blockquote>")
            continue
        if lst:
            flush()
        para.append(s)
    if in_code:
        out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
    flush()
    return "\n".join(out)

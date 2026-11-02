"""One plain-text answer for conversation storage, display, and speech."""

import json
import re

from markdown_it import MarkdownIt
from markdown_it.token import Token

_MARKDOWN = MarkdownIt("commonmark").enable("strikethrough").enable("table")


def _inline(tokens: list[Token]) -> str:
    pieces: list[str] = []
    links: list[tuple[str, int]] = []
    for token in tokens:
        if token.type in {"text", "code_inline"}:
            pieces.append(token.content)
        elif token.type in {"softbreak", "hardbreak"}:
            pieces.append("\n")
        elif token.type == "image":
            pieces.append(token.content)
        elif token.type == "link_open":
            links.append((str(token.attrGet("href") or ""), len(pieces)))
        elif token.type == "link_close" and links:
            url, start = links.pop()
            label = "".join(pieces[start:])
            if url and url != label:
                pieces.append(f" ({url})")
    return "".join(pieces)


def normalize_response(text: str) -> str:
    """Remove parsed presentation syntax without stripping meaningful symbols.

    Normalize only complete answers: partial Markdown remains internal to the
    LLM stream and never becomes the input to speech synthesis.
    """
    # A complete JSON object/array is data, not Markdown. In particular, two
    # multiplication signs in separate JSON strings can otherwise be parsed as
    # emphasis delimiters and silently removed from persisted/speech answers.
    try:
        structured = json.loads(text)
    except (ValueError, RecursionError):
        pass
    else:
        if isinstance(structured, (dict, list)):
            return text.strip()
    blocks: list[str] = []
    for token in _MARKDOWN.parse(text):
        if token.type == "inline":
            content = "\n".join(
                " ".join(line.split()) for line in _inline(token.children or []).splitlines()
            )
            if content.strip() and set(content.strip()) <= {"*", "_", "`", "~"}:
                continue
            blocks.append(content)
        elif token.type in {"fence", "code_block", "html_block"}:
            blocks.append(token.content.rstrip())
    # Collapse spaces within lines and blank lines between blocks, retaining
    # paragraphs, code contents, punctuation, and identifiers.
    lines = "\n\n".join(blocks).splitlines()
    result: list[str] = []
    for line in lines:
        if line or (result and result[-1]):
            result.append(line)
    return "\n".join(result).strip()


def speech_response(text: str) -> str:
    """Speak public prose; structured data stays intact in the displayed transcript."""
    try:
        structured = json.loads(text)
    except (ValueError, RecursionError):
        pass
    else:
        if isinstance(structured, (dict, list)):
            return "The response contains structured information. Please review the text response."
    # Never read a fenced program or hidden machine payload as conversational speech.
    text = re.sub(r"```[\s\S]*?(?:```|$)", "", text)
    text = re.sub(r"\[source:[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}\]", "", text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip()).strip()

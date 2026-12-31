from dataclasses import dataclass
import re
from typing import Protocol

import yaml


# Hosted embeddings do not need a model tokenizer to split these policy sections.
TOKEN_ESTIMATE = re.compile(r"\w+|[^\w\s]")


class Tokenizer(Protocol):
    def encode(self, text: str, *, add_special_tokens: bool = ...) -> list[int]: ...

    def decode(self, token_ids: list[int], *, skip_special_tokens: bool = ...) -> str: ...


@dataclass(frozen=True)
class PolicyMetadata:
    slug: str
    title: str
    version: str


@dataclass(frozen=True)
class PolicyChunkText:
    section_title: str
    content: str
    embedding_text: str


def parse_front_matter(markdown: str) -> tuple[PolicyMetadata, str]:
    if not markdown.startswith("---\n"):
        raise ValueError("Policy document must start with YAML front matter.")
    _, front_matter, body = markdown.split("---", 2)
    metadata = yaml.safe_load(front_matter)
    if not isinstance(metadata, dict):
        raise ValueError("Policy front matter must be a YAML mapping.")

    missing = [key for key in ("slug", "title", "version") if not metadata.get(key)]
    if missing:
        raise ValueError(f"Policy front matter is missing: {', '.join(missing)}.")
    return (
        PolicyMetadata(
            slug=str(metadata["slug"]).strip(),
            title=str(metadata["title"]).strip(),
            version=str(metadata["version"]).strip(),
        ),
        body.strip(),
    )


def _sections(body: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, list[str]]] = []
    current_title: str | None = None
    preamble: list[str] = []

    for line in body.splitlines():
        if line.startswith("## "):
            if current_title is not None:
                sections.append((current_title, preamble))
                preamble = []
            current_title = line[3:].strip()
        elif current_title is None:
            preamble.append(line)
        else:
            preamble.append(line)

    if current_title is not None:
        sections.append((current_title, preamble))
    elif preamble:
        sections.append(("Overview", preamble))

    return [
        (title, "\n".join(lines).strip())
        for title, lines in sections
        if "\n".join(lines).strip()
    ]


def _token_count(tokenizer: Tokenizer | None, text: str) -> int:
    if tokenizer is None:
        return len(TOKEN_ESTIMATE.findall(text))
    return len(tokenizer.encode(text, add_special_tokens=False))


def _tail(tokenizer: Tokenizer | None, text: str, size: int) -> str:
    if tokenizer is None:
        matches = list(TOKEN_ESTIMATE.finditer(text))
        return text[matches[-min(size, len(matches))].start():] if matches else ""
    return tokenizer.decode(tokenizer.encode(text, add_special_tokens=False)[-size:], skip_special_tokens=True)


def _split_long_section(
    section: str,
    tokenizer: Tokenizer | None,
    target_tokens: int,
    overlap_tokens: int,
) -> list[str]:
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", section) if part.strip()]
    groups: list[list[str]] = []
    current: list[str] = []

    for paragraph in paragraphs:
        candidate = "\n\n".join([*current, paragraph])
        if current and _token_count(tokenizer, candidate) > target_tokens:
            groups.append(current)
            current = [paragraph]
        else:
            current.append(paragraph)
    if current:
        groups.append(current)

    chunks: list[str] = []
    for index, group in enumerate(groups):
        content = "\n\n".join(group)
        if index and overlap_tokens:
            overlap = _tail(tokenizer, chunks[-1], overlap_tokens).strip()
            if overlap:
                content = f"{overlap}\n\n{content}"
        chunks.append(content)
    return chunks


def chunk_policy(
    metadata: PolicyMetadata,
    body: str,
    tokenizer: Tokenizer | None,
    *,
    target_tokens: int = 400,
    max_single_section_tokens: int = 500,
    overlap_tokens: int = 50,
) -> list[PolicyChunkText]:
    if target_tokens <= overlap_tokens or overlap_tokens < 0:
        raise ValueError("target_tokens must be greater than a non-negative overlap_tokens value.")

    output: list[PolicyChunkText] = []
    for section_title, section_text in _sections(body):
        if _token_count(tokenizer, section_text) <= max_single_section_tokens:
            pieces = [section_text]
        else:
            pieces = _split_long_section(section_text, tokenizer, target_tokens, overlap_tokens)
        for content in pieces:
            output.append(
                PolicyChunkText(
                    section_title=section_title,
                    content=content,
                    embedding_text=f"{metadata.title}\n{section_title}\n{content}",
                )
            )
    return output

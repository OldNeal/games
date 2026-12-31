"""Matching Russian answers and checking clues against the game's vocabulary."""

import re
from functools import lru_cache


def _tokens(text):
    return re.findall(r"[a-zа-я0-9]+", text.casefold().replace("ё", "е"))


@lru_cache(maxsize=1024)
def _variants(answer, aliases):
    return frozenset(" ".join(_tokens(name)) for name in (answer, *aliases))


def _one_typo(left, right):
    if abs(len(left) - len(right)) > 1:
        return False
    if len(left) > len(right):
        left, right = right, left
    index = next((i for i, char in enumerate(left) if char != right[i]), len(left))
    if len(left) != len(right):
        return left[index:] == right[index + 1:]
    if left[index + 1:] == right[index + 1:]:
        return True
    return (left[index:index + 2] == right[index:index + 2][::-1]
            and left[index + 2:] == right[index + 2:])


def matches(text, answer, catalog, *, character=False):
    tokens = _tokens(text)
    if character and len(tokens) > 1 and tokens[0] == "я":
        tokens.pop(0)
    if len(tokens) > 1 and tokens[0] == "это":
        tokens.pop(0)
    guess = " ".join(tokens)
    variants = _variants(answer, catalog[answer])
    if guess in variants:
        return True
    if not any(len(name) >= 5 and _one_typo(guess, name) for name in variants):
        return False
    # A different valid answer or an ambiguous typo should never score.
    return not any(
        _one_typo(guess, name)
        for other, aliases in catalog.items() if other != answer
        for name in _variants(other, aliases)
    )


_ENDING = re.compile(
    r"(?:ыми|ими|ого|его|ому|ему|ами|ями|ах|ях|ов|ев|ам|ям|ом|ем|ой|ей|"
    r"ая|яя|ое|ее|ые|ие|ый|ий|ую|юю|ых|их|ым|им|[аеиоуыюяь])$"
)


def _stem(token):
    stem = _ENDING.sub("", token)
    if len(stem) < 3:
        return token
    return stem.rstrip("ь")


# Short or alternating roots need narrower checks than a generic prefix match.
_ROOTS = {
    "бог": ("богин", "боже", "божь", "богос", "богобор"),
    "богин": ("боже", "божь", "богос"),
    "дух": ("духов",),
    "мир": ("миров", "мирн", "мироздан"),
    "мор": ("морск", "моряк", "мореплав"),
    "ноч": ("ночн", "ночев", "ночлег"),
    "пут": ("путев", "путник", "путеш"),
    "шут": ("шутк", "шутит", "шутов", "шутлив"),
    "бумажн": ("бумаг", "бумаж"),
    "сердц": ("сердеч",),
    "серебрян": ("серебр",),
    "тар": ("таролог",),
}


def violates(text, answer, catalog):
    words = _tokens(text)
    clue = f" {' '.join(words)} "
    for variant in _variants(answer, catalog[answer]):
        if f" {variant} " in clue:
            return True
        for token in variant.split():
            if len(token) < 3 or token.isdigit():
                continue
            if token in words:
                return True
            stem = _stem(token)
            if stem == "ночн":
                stem = "ноч"
            for word in words:
                if _stem(word) == stem:
                    return True
                if stem in _ROOTS and word.startswith(_ROOTS[stem]):
                    return True
                if len(stem) >= 4 and word.startswith(stem):
                    return True
                if len(token) >= 5 and _one_typo(word, token):
                    return True
    return False

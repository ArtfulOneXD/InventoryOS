"""Canonical vocabulary for variant Color / Size attributes.

Used both by the storefront filter (to surface clean filter options) and by
data-migration backfills (to convert legacy free-form option_label strings
into structured VariantAttribute rows).
"""

from __future__ import annotations

import re

COLOR_VOCAB: dict[str, str] = {
    "black": "Black", "white": "White", "red": "Red", "blue": "Blue",
    "green": "Green", "yellow": "Yellow", "orange": "Orange", "pink": "Pink",
    "purple": "Purple", "lilac": "Lilac", "gold": "Gold", "silver": "Silver",
    "bronze": "Bronze", "beige": "Beige", "brown": "Brown",
    "grey": "Grey", "gray": "Grey",
    "darkgrey": "Dark Grey", "dark grey": "Dark Grey", "dark-grey": "Dark Grey",
    "peach": "Peach", "teal": "Teal",
    "turquoise": "Turquoise", "turquise": "Turquoise",
    "navy": "Navy", "coral": "Coral", "cream": "Cream",
    "emerald": "Emerald", "multicolor": "Multicolor", "metallic": "Metallic",
    "ancient-gold": "Ancient Gold", "ancient gold": "Ancient Gold",
    "peacock blue": "Peacock Blue", "rose": "Rose", "ivory": "Ivory",
    "olive": "Olive", "burgundy": "Burgundy", "chocolate": "Chocolate",
}

SIZE_VOCAB: dict[str, str] = {
    "xs": "XS", "x-small": "X-Small",
    "s": "S", "small": "Small",
    "m": "M", "medium": "Medium",
    "l": "L", "large": "Large",
    "xl": "XL", "x-large": "X-Large", "xxl": "XXL",
}

SIZE_ORDER: dict[str, float] = {
    "XS": 1, "X-Small": 1.5, "S": 2, "Small": 2.5,
    "M": 3, "Medium": 3.5, "L": 4, "Large": 4.5,
    "XL": 5, "X-Large": 5.5, "XXL": 6,
}

_SPLIT_RE = re.compile(r"[/,+&]|\band\b|\bwith\b", re.IGNORECASE)


def normalize_tokens(label: str, dimension: str) -> list[str]:
    """Extract canonical color/size tokens from a free-form label.

    Color labels split on punctuation *and* whitespace so "blue yellow" yields
    both Blue and Yellow. Size labels only split on punctuation so a phrase
    like "Small flowers" does not pollute the Size dimension with "Small".
    """
    if not label:
        return []
    chunks = [c.strip(" -.") for c in _SPLIT_RE.split(label.lower()) if c.strip()]
    vocab = COLOR_VOCAB if dimension == "color" else SIZE_VOCAB
    out: list[str] = []
    seen: set[str] = set()
    for chunk in chunks:
        if chunk in vocab:
            disp = vocab[chunk]
            if disp not in seen:
                seen.add(disp)
                out.append(disp)
            continue
        if dimension != "color":
            continue
        for word in chunk.split():
            w = word.strip(" -.,'\"")
            if w in vocab:
                disp = vocab[w]
                if disp not in seen:
                    seen.add(disp)
                    out.append(disp)
    return out


# ── Layer 1: legacy data normalization rules ─────────────────────────────────

OPTION_TYPE_RENAMES: dict[str, str] = {
    "color": "Color",
    "Color": "Color",
    "size": "Size",
    "Size": "Size",
    "Style": "Style",
    "style": "Style",
    "Design": "Design",
    "design": "Design",
}

# Preferred display casing for canonical labels.
LABEL_CASE_FIXES: dict[str, str] = {
    "blue": "Blue", "green": "Green", "pink": "Pink", "white": "White",
    "grey": "Grey", "purple": "Purple", "red": "Red", "black": "Black",
    "yellow": "Yellow", "orange": "Orange", "gold": "Gold", "silver": "Silver",
}

LABEL_TYPO_FIXES: dict[str, str] = {
    "turquise": "Turquoise",
    "Small flowes / white+red": "Small flowers / white+red",
}

from __future__ import annotations

import re


COLOR_ALIASES: dict[str, str] = {
    "белая ночь": "9002",
    "сигнально белый": "9003",
    "сигнально-белый": "9003",
    "белый": "9003",
    "черный": "9005",
    "чёрный": "9005",
    "графит": "7024",
    "графитовый": "7024",
    "шоколад": "8017",
    "шоколадно коричневый": "8017",
    "шоколадно-коричневый": "8017",
    "желтый": "1018",
    "жёлтый": "1018",
    "оранжевый": "2004",
    "рубин": "3003",
    "красное вино": "3005",
    "зеленая листва": "6002",
    "зелёная листва": "6002",
    "зеленый мох": "6005",
    "зелёный мох": "6005",
    "ультрамарин": "5002",
    "синий": "5005",
    "морская волна": "5021",
    "серый": "7004",
}


def normalize_color(value: str) -> str | None:
    normalized = _normalize(value)
    ral_match = re.search(r"\b(?:ral\s*)?([1-9][0-9]{3})\b", normalized)
    if ral_match:
        return ral_match.group(1)
    return COLOR_ALIASES.get(normalized)


def _normalize(value: str) -> str:
    return " ".join(value.casefold().replace("ё", "е").strip().split())


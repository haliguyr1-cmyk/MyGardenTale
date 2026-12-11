"""
Flower name rules, the same as the website's src/lib/names.ts: punctuation only separates words, and
the same words in any order are the same flower ("Peach Moon" = "Moon, Peach").
"""
import re
import unicodedata


def tokenize(name: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    plain = plain.replace("'", "").replace("’", "")
    return re.findall(r"[a-z0-9]+", plain)


def canonical_key(name: str) -> str:
    return " ".join(sorted(tokenize(name)))

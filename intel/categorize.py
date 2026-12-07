import re
from functools import lru_cache


@lru_cache(maxsize=512)
def _pattern(keyword: str) -> re.Pattern:
    # Match at a word start, so "rag" hits "RAG pipeline" but not "storage"; "quantiz" still hits "quantized".
    return re.compile(r"(?<![a-z0-9])" + re.escape(keyword.lower()))


def categorize(text: str, rules: dict[str, list[str]]) -> str:
    text = (text or "").lower()
    for category, keywords in rules.items():
        if any(_pattern(k).search(text) for k in keywords):
            return category
    return "other"

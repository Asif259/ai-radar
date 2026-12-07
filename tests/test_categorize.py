from intel.categorize import categorize

RULES = {"agents": ["agent", "mcp"], "coding assistants": ["coding", "agent"], "RAG & search": ["rag"]}


def test_categorize_first_match_wins():
    assert categorize("A coding agent", RULES) == "agents"


def test_categorize_case_insensitive():
    assert categorize("Building with MCP", RULES) == "agents"


def test_categorize_matches_word_start_only():
    assert categorize("Cloud storage tips", RULES) == "other"  # "rag" inside "storage"
    assert categorize("RAG-based search", RULES) == "RAG & search"


def test_categorize_other():
    assert categorize("Weather report", RULES) == "other"
    assert categorize("", RULES) == "other"

from intel.trends import rising_terms

STOP = {"the", "and", "with", "for", "new"}


def test_rising_term_ranks_first():
    recent = ["mcp llm", "mcp llm", "mcp llm"]
    prior = ["llm", "llm", "llm"]
    got = rising_terms(recent, prior, STOP)
    assert got[0] == ("mcp", 3, 0)
    assert ("llm", 3, 3) in got
    assert got.index(("llm", 3, 3)) > 0


def test_bigrams_counted():
    got = rising_terms(["AI code review tool", "code review agents"], [], STOP)
    assert ("code review", 2, 0) in got


def test_bigram_skips_stopword_pairs():
    got = dict((t, r) for t, r, _ in rising_terms(["the agents and tools", "the agents"], [], STOP))
    assert "the agents" not in got
    assert got["agents"] == 2


def test_stopwords_removed():
    got = [t for t, _, _ in rising_terms(["the new thing", "the new thing"], [], STOP)]
    assert "the" not in got and "new" not in got
    assert "thing" in got


def test_once_per_title():
    got = rising_terms(["agent agent agent", "agent"], [], STOP)
    assert ("agent", 2, 0) in got


def test_min_recent_count_and_top():
    titles = [f"word{n} word{n}x" for n in range(30)] * 2
    got = rising_terms(titles, [], STOP, top=15)
    assert len(got) == 15
    assert rising_terms(["once only"], [], STOP) == []


def test_keeps_tech_tokens():
    got = [t for t, _, _ in rising_terms(["c++ and gpt-5", "c++ and gpt-5"], [], STOP)]
    assert "c++" in got and "gpt-5" in got

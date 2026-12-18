"""connect: normalising the address of an OpenAI-compatible server."""
import pytest

from flintbox import connect


@pytest.mark.parametrize("given, expected", [
    ("localhost:8080", "http://localhost:8080"),
    ("http://127.0.0.1:11434/", "http://127.0.0.1:11434"),
    ("http://x/v1/chat/completions", "http://x/v1"),
])
def test_normalize_base(given, expected):
    assert connect.normalize_base(given) == expected

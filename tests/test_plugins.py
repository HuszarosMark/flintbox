"""plugins: a marketplace file is someone else's data – names, paths and git addresses are checked."""

import pytest

from flintbox import plugins


def test_plain_names_are_accepted():
    assert plugins._name("ok-name") == "ok-name"


@pytest.mark.parametrize("bad", ["../x", "a/b", "a\\b", "", ".."])
def test_names_that_are_paths_are_refused(bad):
    with pytest.raises(Exception):
        plugins._name(bad)


def test_relative_paths_stay_inside_their_base(tmp_path):
    assert plugins._rel(tmp_path, "sub/dir") == (tmp_path / "sub" / "dir").resolve()
    with pytest.raises(Exception):
        plugins._rel(tmp_path, "../outside")


@pytest.mark.parametrize("url", ["https://github.com/a/b", "git@github.com:a/b.git", "ssh://git@host/a.git"])
def test_git_addresses_allowed(url):
    assert plugins._url(url) == url


@pytest.mark.parametrize("url", ["-oProxyCommand=calc", "file:///c:/x", "http://insecure/x", ""])
def test_git_addresses_refused(url):
    with pytest.raises(RuntimeError):
        plugins._url(url)


def test_front_matter():
    assert plugins._fm("---\nname: x\ndescription: y\n---\nbody") == ({"name": "x", "description": "y"}, "body")
    assert plugins._fm("no front matter")[1] == "no front matter"


def test_a_description_over_several_lines():
    from flintbox import plugins
    meta, body = plugins._fm("---\nname: x\ndescription: >-\n  First line\n  second: line\n\nlicense: MIT\n---\nBody")
    assert meta == {"name": "x", "description": "First line second: line", "license": "MIT"} and body == "Body"

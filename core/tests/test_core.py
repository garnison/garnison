import garnison_core


def test_version_is_set():
    assert garnison_core.__version__


def test_api_version():
    assert garnison_core.API_VERSION == "garnison.dev/v1"

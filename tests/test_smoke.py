"""Smoke tests for the project skeleton (M0)."""


def test_package_imports_and_has_version():
    import guarded_config

    assert isinstance(guarded_config.__version__, str)


def test_mock_api_docstring_says_mock():
    import guarded_config.mock_api

    assert "MOCK" in (guarded_config.mock_api.__doc__ or "")

from pathlib import Path


def test_project_configuration_exists():
    config_file = Path("pyproject.toml")
    assert config_file.exists()


def test_project_configuration_has_correct_name():
    config_file = Path("pyproject.toml")
    content = config_file.read_text(encoding="utf-8")
    assert 'name = "seo-audit"' in content
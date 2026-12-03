import os

from local_env import ENV_FILE, load_local_env


def test_env_file_sits_next_to_the_backend_code():
    assert ENV_FILE.name == ".env"
    assert (ENV_FILE.parent / "local_env.py").exists()


def test_values_from_the_file_are_loaded(tmp_path, monkeypatch):
    monkeypatch.delenv("PORTFOLENS_TEST_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("PORTFOLENS_TEST_KEY=from-file\n")
    assert load_local_env(env_file) is True
    assert os.environ["PORTFOLENS_TEST_KEY"] == "from-file"
    monkeypatch.delenv("PORTFOLENS_TEST_KEY")


def test_real_environment_variables_win(tmp_path, monkeypatch):
    """Render's settings must never be replaced by a stray .env file."""
    monkeypatch.setenv("PORTFOLENS_TEST_KEY", "from-render")
    env_file = tmp_path / ".env"
    env_file.write_text("PORTFOLENS_TEST_KEY=from-file\n")
    load_local_env(env_file)
    assert os.environ["PORTFOLENS_TEST_KEY"] == "from-render"


def test_missing_file_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("PORTFOLENS_TEST_KEY", raising=False)
    assert load_local_env(tmp_path / "nope.env") is False
    assert "PORTFOLENS_TEST_KEY" not in os.environ
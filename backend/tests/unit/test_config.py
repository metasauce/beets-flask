import os
import shutil
import tempfile
from pathlib import Path

import pytest
import yaml
from eyconf.validation import MultiConfigurationError
from eyconf.validation.exceptions import ConfigurationError

from beets_flask.config import get_config, server_config


@pytest.fixture()
def hide_config():
    """We have to be carful to not delete our defaults"""
    config = get_config()
    paths = [config.get_beets_config_path(), config.get_beets_flask_config_path()]

    for p in paths:
        shutil.move(p, str(p) + "_bak")

    yield

    for p in paths:
        try:
            p.unlink()
        except FileNotFoundError:
            pass
        shutil.move(f"{p}_bak", p)


class TestConfig:
    def test_testing_database_directory_is_created_only_for_testing(
        self, tmp_path, monkeypatch
    ):
        created_dirs: list[Path] = []

        def make_temp_dir(prefix):
            directory = tmp_path / f"{prefix}{len(created_dirs)}"
            directory.mkdir()
            created_dirs.append(directory)
            return str(directory)

        monkeypatch.setattr(server_config.tempfile, "mkdtemp", make_temp_dir)
        previous_testing_dir = server_config.testing_db_dir
        previous_config = server_config.config

        server_config.init_server_config("dev_local")
        assert created_dirs == []

        config = server_config.init_server_config("test")
        test_dir = created_dirs[0]
        assert test_dir.is_dir()
        assert config.DATABASE_URI == f"sqlite:///{test_dir / 'test.db'}"

        second_config = server_config.init_server_config("test")
        assert len(created_dirs) == 1
        assert second_config.DATABASE_URI == config.DATABASE_URI

        shutil.rmtree(test_dir)
        assert not test_dir.exists()
        server_config.testing_db_dir = previous_testing_dir
        server_config.config = previous_config

    def test_path_getters(self):
        """Test that config path getters return correct paths."""
        config = get_config()
        beets_path = config.get_beets_config_path()
        beets_flask_path = config.get_beets_flask_config_path()

        assert beets_path.is_relative_to(os.environ["BEETSDIR"])
        assert beets_flask_path.is_relative_to(os.environ["BEETSFLASKDIR"])

    def test_write_examples(self, hide_config):
        """Test that example config files are written as user defaults."""

        config = get_config()
        beets_path = config.get_beets_config_path()
        beets_flask_path = config.get_beets_flask_config_path()

        config.write_examples_as_user_defaults()

        assert beets_path.exists()
        assert beets_flask_path.exists()

    def test_set_and_validate(self):
        """Test that config validation works as expected."""
        config = get_config()

        # test that wrongly typed fields raise errors
        config.data.gui.num_preview_workers = "not an int"  # type: ignore

        with pytest.raises((ConfigurationError, MultiConfigurationError)):
            config.validate()

        # eyconf currently does not forbid setting wrong types
        # so we can work with that in the mean time
        assert config.data.gui.num_preview_workers == "not an int"

    def test_reload(self):
        """Test that config reload works as expected."""

        config = get_config()
        config.data.gui.num_preview_workers = "not an int"  # type: ignore

        # previous set should have modified global singleton
        config = get_config()
        assert config.data.gui.num_preview_workers == "not an int"

        # test reloading via kwarg
        config = get_config(force_reload=True)
        assert config.data.gui.num_preview_workers != "not an int"

        # Modify a field
        original_value = config.data.directory
        config.data.directory = "/some/other/path"

        # Reload the config
        config.reload()

        # Check that the field is back to original value
        assert config.data.directory == original_value

        # test reloading from file modifications that occur during runtime
        beets_flask_path = config.get_beets_flask_config_path()
        with open(beets_flask_path) as f:
            content = f.read()
        modified_content = content.replace(
            "num_preview_workers: 4", "num_preview_workers: 7"
        )
        with open(beets_flask_path, "w") as f:
            f.write(modified_content)

        config.reload()
        assert config.data.gui.num_preview_workers == 7

        # revert changes on disk
        with open(beets_flask_path, "w") as f:
            f.write(content)

    def test_reraise_yaml_errors(self, tmp_path):
        """Yaml errors need to be raised as configuration errors!"""
        invalid_config = tmp_path / "invalid_extra.yaml"
        with open(invalid_config, "w") as f:
            # use an unquoted template function in the paths section
            f.write(
                "paths:\n"
                "    albumtype:compilation: "
                "%if{$test,Albums/$albumartist/,Compilations/}$album"
                "%aunique{}/$title\n"
            )

        config = get_config(force_reload=True)

        with pytest.raises(ConfigurationError):
            config.reload(invalid_config)

    def test_commit_to_beets(self):
        """Test that committing to beets config works as expected."""
        import beets

        # pass commit_to_beets, to makkee sure both configs are in sync
        config = get_config(force_reload=True, commit_to_beets=True)

        # Modify a field in beets-flask config
        old_directory = config.data.directory
        new_directory = "/new/music/directory"
        config.data.directory = new_directory

        # Changes should not be in beets yet
        assert beets.config["directory"].get() == old_directory
        assert config.beets_config["directory"].get() == old_directory

        # Commit to beets config
        config.commit_to_beets()

        # Check that the beets config has been updated
        assert beets.config["directory"].get() == new_directory
        assert config.beets_config["directory"].get() == new_directory

        # Revert changes
        config.data.directory = old_directory
        config.commit_to_beets()

    def test_commit_to_beets_alias(self):
        """
        For reserved keywords, we use eyconfs aliasing.
        """
        import beets

        config = get_config()

        # we dont know if keep might be the old action
        config.data.import_.duplicate_action = "keep"
        config.commit_to_beets()
        assert beets.config["import"]["duplicate_action"].get() == "keep"

        config.data.import_.duplicate_action = "skip"
        config.commit_to_beets()
        assert beets.config["import"]["duplicate_action"].get() == "skip"

        config.data.import_.duplicate_action = "remove"
        config.commit_to_beets()
        assert beets.config["import"]["duplicate_action"].get() == "remove"


class TestValidationFixes:
    def test_inbox_folder_name_from_heading(self):
        """Inbox names are optional, check order and defaults."""

        config = get_config()

        with tempfile.TemporaryDirectory() as temp_dir:
            temp = {
                "gui": {
                    "inbox": {
                        "folders": {
                            "inbox_1": {"path": temp_dir},
                            "inbox_2": {"path": temp_dir, "name": "a"},
                        }
                    }
                }
            }
            temp_path = Path(temp_dir) / "temp1.yaml"
            with open(temp_path, "w") as f:
                yaml.dump(temp, f)

            config = config.reload(extra_yaml_path=temp_path)
            assert config.data.gui.inbox.folders["inbox_1"].name == "inbox_1"
            assert config.data.gui.inbox.folders["inbox_2"].name == "a"

    def test_inbox_folder_does_not_exist(self):
        config = get_config()

        with tempfile.TemporaryDirectory() as temp_dir:
            temp = {
                "gui": {
                    "inbox": {
                        "folders": {
                            "inbox_1": {"path": Path(temp_dir) / "foo"},
                        }
                    }
                }
            }
            temp_path = Path(temp_dir) / "temp1.yaml"
            with open(temp_path, "w") as f:
                yaml.dump(temp, f)

            with pytest.raises(Exception):
                config = config.reload(extra_yaml_path=temp_path)

    def test_slash_removal(self):
        pass

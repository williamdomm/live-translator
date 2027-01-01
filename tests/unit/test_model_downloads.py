"""A model counts as downloaded only when all its files are there."""

import huggingface_hub
import pytest
from huggingface_hub.errors import IncompleteSnapshotError

from livetrans.config.catalog import CANDIDATES, is_on_disk

MODEL = CANDIDATES["whisper-turbo-mlx"]


@pytest.mark.parametrize("complete", [True, False])
def test_an_interrupted_download_is_still_missing(monkeypatch, tmp_path, complete):
    def snapshot(repo, *, local_files_only):
        assert repo == MODEL.repo and local_files_only
        if not complete:
            raise IncompleteSnapshotError("2 files are missing", snapshot_path=str(tmp_path))
        return str(tmp_path)

    monkeypatch.setattr(huggingface_hub, "snapshot_download", snapshot)
    assert is_on_disk(MODEL, {MODEL.repo}) is complete
    assert not is_on_disk(MODEL, set())

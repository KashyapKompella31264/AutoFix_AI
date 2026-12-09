"""Docker transport fixtures; production archive/XML parsing stays active in tests."""

import io
import tarfile
from types import SimpleNamespace


def archive_bytes(xml, name):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w") as tar:
        info = tarfile.TarInfo(name)
        info.size = len(xml)
        tar.addfile(info, io.BytesIO(xml))
    return output.getvalue()


def archive_client(xml, fail=None):
    def get_archive(container, path, chunk_size):
        if fail is not None:
            raise fail
        return iter([archive_bytes(xml, path.rsplit("/", 1)[1])]), {"size": len(xml)}

    return SimpleNamespace(api=SimpleNamespace(get_archive=get_archive), close=lambda: None)

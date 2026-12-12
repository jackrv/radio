"""UUID активного маячка для застосунків на тому самому радіовузлі."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4

from shared.paths import place


def published_path():
    return Path("/run/user") / str(os.getuid()) / "radio345-beacon" / "uuid"


def read_uuid(path):
    try:
        with path.open(encoding="ascii") as stream:
            return UUID(stream.read(64).strip())
    except (OSError, UnicodeError, ValueError):
        return None


def write_uuid(path, value):
    with NamedTemporaryFile(mode="w", encoding="ascii", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            with stream:
                stream.write(f"{value}\n")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def managed_uuid(root):
    path = place(root, ".local-home-beacon-id", allow_legacy=False)
    value = read_uuid(path)
    if value is None:
        value = uuid4()
        write_uuid(path, value)
    return value

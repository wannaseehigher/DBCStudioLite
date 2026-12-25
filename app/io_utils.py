"""原子文件写入工具。

先写同目录临时文件，成功后再 os.replace 覆盖目标路径，
避免写盘中断、异常或断电导致原有 DBC / ARXML / Excel 损坏。
"""
from __future__ import annotations

import os
import tempfile
from contextlib import contextmanager
from typing import BinaryIO, Iterator


@contextmanager
def atomic_file(path: str, mode: str = "wb", **kwargs) -> Iterator[BinaryIO]:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".tmp_", dir=directory)
    try:
        with os.fdopen(fd, mode, **kwargs) as fp:
            yield fp
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_text(path: str, text: str, encoding: str = "utf-8") -> None:
    with atomic_file(path, "w", encoding=encoding, newline="\n") as fp:
        fp.write(text)

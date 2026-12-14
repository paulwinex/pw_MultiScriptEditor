import json
import os
import tempfile
from contextlib import contextmanager

from multi_script_editor.vendor.Qt.QtCore import QLockFile


@contextmanager
def locked_json(path):
    folder = os.path.dirname(path)
    if folder and not os.path.exists(folder):
        os.makedirs(folder, exist_ok=True)
    lock = QLockFile(path + '.lock')
    if not lock.tryLock(5000):
        raise OSError(f'Could not lock settings file: {path}')
    try:
        yield
    finally:
        lock.unlock()


def read_json(path):
    """Read JSON from UTF-8 (with or without BOM), falling back to legacy UTF-16."""
    for encoding in ('utf-8-sig', 'utf-16'):
        try:
            with open(path, 'r', encoding=encoding) as stream:
                return json.load(stream)
        except (UnicodeError, json.JSONDecodeError):
            continue
    raise ValueError(f'Could not decode JSON file: {path}')


def write_json(path, data):
    folder = os.path.dirname(path)
    if folder and not os.path.exists(folder):
        os.makedirs(folder, exist_ok=True)
    descriptor, temporary_path = tempfile.mkstemp(
        suffix='.tmp',
        dir=folder or None,
    )
    os.close(descriptor)
    try:
        with open(temporary_path, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, indent=4, ensure_ascii=False)
        os.replace(temporary_path, path)
    finally:
        if os.path.exists(temporary_path):
            os.remove(temporary_path)

import os
import shutil
import tempfile


def write_file_text_atomic(path, text, encoding='utf-8'):
    """Write text to path atomically via a temporary file in the same directory."""
    abs_path = os.path.realpath(os.path.abspath(path))
    parent_dir = os.path.dirname(abs_path)
    if parent_dir and not os.path.exists(parent_dir):
        os.makedirs(parent_dir, exist_ok=True)
    descriptor, temporary_path = tempfile.mkstemp(
        prefix='.mse_tmp_',
        suffix='.tmp',
        dir=parent_dir or None,
    )
    os.close(descriptor)
    try:
        with open(temporary_path, 'w', encoding=encoding) as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if os.path.exists(abs_path):
            try:
                shutil.copymode(abs_path, temporary_path)
            except OSError:
                pass
        os.replace(temporary_path, abs_path)
    finally:
        if os.path.exists(temporary_path):
            try:
                os.remove(temporary_path)
            except OSError:
                pass


def read_file_text_with_info(path, raise_on_error=True):
    """
    Read text as (text, used_replacement), propagating I/O errors by default.
    """
    if not os.path.exists(path):
        if raise_on_error:
            raise FileNotFoundError(path)
        return "", False

    # 1. Try utf-8-sig to automatically handle UTF-8 with BOM and normal UTF-8
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            return f.read(), False
    except UnicodeError:
        pass
    except OSError:
        if raise_on_error:
            raise

    # 2. Try utf-16 (covers UTF-16 LE and UTF-16 BE with BOM)
    try:
        with open(path, 'r', encoding='utf-16') as f:
            return f.read(), False
    except UnicodeError:
        pass
    except OSError:
        if raise_on_error:
            raise

    # 3. Fallback to utf-8 with errors='replace' to avoid UnicodeDecodeError entirely
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            return f.read(), True
    except OSError:
        if raise_on_error:
            raise
    except Exception:
        pass

    # 4. Final fallback with default encoding and errors='replace'
    try:
        with open(path, 'r', errors='replace') as f:
            return f.read(), True
    except OSError:
        if raise_on_error:
            raise
        return "", False
    except Exception:
        return "", False


def read_file_text(path):
    """
    Safely read text from a file, trying multiple encodings and falling back gracefully.
    """
    return read_file_text_with_info(path)[0]

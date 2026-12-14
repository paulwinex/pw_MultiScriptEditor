import os
import tempfile
import subprocess


class GitManager(object):
    """
    Provides Git repository integration via system `git` CLI executions.
    Designed to operate without third-party python dependencies.
    """

    @staticmethod
    def _get_subprocess_flags():
        """Get flags to hide console window on Windows platform."""
        flags = 0
        if os.name == 'nt':
            flags |= getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)
        return flags

    @classmethod
    def run_git_cmd(cls, args, cwd=None, timeout=10):
        """
        Executes a git command and returns (returncode, stdout, stderr).
        Preserves leading whitespace in stdout (essential for `git status --porcelain`).
        """
        try:
            cmd = ['git'] + args
            completed = subprocess.run(
                cmd,
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                creationflags=cls._get_subprocess_flags(),
            )
            stdout = completed.stdout.decode('utf-8', errors='replace').rstrip('\r\n')
            stderr = completed.stderr.decode('utf-8', errors='replace').strip()
            return completed.returncode, stdout, stderr
        except subprocess.TimeoutExpired:
            return -1, '', f'Git command timed out after {timeout}s'
        except Exception as e:
            return -1, '', str(e)

    @classmethod
    def get_repo_root(cls, file_path):
        """
        Returns absolute path of the root directory of the git repo containing file_path,
        or None if not inside a git repo.
        """
        if not file_path or not os.path.exists(file_path):
            return None
        folder = os.path.dirname(os.path.abspath(file_path))
        code, stdout, _ = cls.run_git_cmd(['rev-parse', '--show-toplevel'], cwd=folder)
        if code == 0 and stdout:
            return os.path.normpath(stdout.strip())
        return None

    @classmethod
    def is_in_repo(cls, file_path):
        """Returns True if file_path is inside a git repository."""
        return cls.get_repo_root(file_path) is not None

    @staticmethod
    def _empty_file_status():
        return {
            'in_repo': False,
            'repo_root': None,
            'branch': '',
            'status_code': 'CLEAN',
            'status_text': 'Clean',
            'is_modified': False,
            'is_staged': False,
            'is_untracked': False,
            'relative_path': '',
        }

    @staticmethod
    def _apply_porcelain_status(result, x, y):
        if x == '?' and y == '?':
            result['status_code'] = 'U'
            result['status_text'] = 'Untracked'
            result['is_untracked'] = True
            return

        if x in ('M', 'A', 'R', 'C', 'D'):
            result['is_staged'] = True
        if y in ('M', 'D'):
            result['is_modified'] = True

        if result['is_staged'] and result['is_modified']:
            result['status_code'] = 'M+'
            result['status_text'] = 'Staged & Modified'
        elif result['is_staged']:
            if x == 'A':
                result['status_code'] = 'A'
                result['status_text'] = 'Added (Staged)'
            else:
                result['status_code'] = 'S'
                result['status_text'] = 'Staged'
        elif result['is_modified']:
            result['status_code'] = 'M'
            result['status_text'] = 'Modified'
        elif x == 'D' or y == 'D':
            result['status_code'] = 'D'
            result['status_text'] = 'Deleted'

    @staticmethod
    def _path_is_within(path, root):
        try:
            common_path = os.path.commonpath((path, root))
        except ValueError:
            return False
        return os.path.normcase(common_path) == os.path.normcase(root)

    @classmethod
    def _known_repo_root_for_path(cls, path, known_roots):
        for root in sorted(known_roots, key=len, reverse=True):
            if not cls._path_is_within(path, root):
                continue

            folder = os.path.dirname(path)
            while os.path.normcase(folder) != os.path.normcase(root):
                if os.path.exists(os.path.join(folder, '.git')):
                    return None
                parent = os.path.dirname(folder)
                if parent == folder:
                    return None
                folder = parent
            return root
        return None

    @staticmethod
    def _parse_porcelain_branch(header):
        """Parse branch name from a `git status --porcelain=v1 -b` header record."""
        if not header.startswith('## '):
            return ''
        body = header[3:].strip()
        if body.startswith('HEAD ('):
            return 'HEAD'
        for prefix in ('No commits yet on ', 'Initial commit on '):
            if body.startswith(prefix):
                body = body[len(prefix):]
                break
        if '...' in body:
            body = body.split('...', 1)[0]
        elif ' ' in body:
            body = body.split(' ', 1)[0]
        return body.strip()

    @classmethod
    def get_files_status(cls, file_paths):
        """Return Git status data for multiple files, grouped by repository."""
        results = {}
        repo_groups = {}
        known_roots = []

        for file_path in file_paths:
            if not file_path:
                continue

            abs_path = os.path.abspath(file_path)
            cache_path = os.path.normcase(abs_path)
            if cache_path in results:
                continue
            result = cls._empty_file_status()
            results[cache_path] = result
            if not os.path.exists(abs_path):
                continue

            repo_root = cls._known_repo_root_for_path(
                abs_path,
                known_roots,
            )
            if repo_root is None:
                repo_root = cls.get_repo_root(abs_path)
                if not repo_root:
                    continue
                known_roots.append(repo_root)

            try:
                rel_path = os.path.relpath(abs_path, repo_root)
            except ValueError:
                rel_path = os.path.basename(abs_path)

            result['in_repo'] = True
            result['repo_root'] = repo_root
            result['relative_path'] = rel_path
            repo_groups.setdefault(repo_root, []).append(
                (cache_path, rel_path)
            )

        for repo_root, entries in repo_groups.items():
            rel_paths = [rel_path for _, rel_path in entries]
            code, stdout, _ = cls.run_git_cmd(
                ['status', '--porcelain=v1', '-z', '-b', '--'] + rel_paths,
                cwd=repo_root,
            )
            if code != 0 or not stdout:
                continue

            branch = ''
            statuses = {}
            records = stdout.split('\0')
            index = 0
            while index < len(records):
                record = records[index]
                index += 1
                if record.startswith('## '):
                    branch = cls._parse_porcelain_branch(record)
                    continue
                if len(record) < 4:
                    continue
                x, y = record[0], record[1]
                rel_path = record[3:]
                statuses[os.path.normcase(os.path.normpath(rel_path))] = (
                    x,
                    y,
                )
                if x in ('R', 'C') and index < len(records):
                    index += 1

            for cache_path, rel_path in entries:
                results[cache_path]['branch'] = branch
                status = statuses.get(
                    os.path.normcase(os.path.normpath(rel_path))
                )
                if status:
                    cls._apply_porcelain_status(
                        results[cache_path],
                        *status,
                    )

        return results

    @classmethod
    def get_file_status(cls, file_path):
        """
        Returns status dictionary for file_path:
        {
            'in_repo': bool,
            'repo_root': str,
            'branch': str,
            'status_code': str ('M', 'U', 'A', 'S', 'M+', 'CLEAN', etc.),
            'status_text': str,
            'is_modified': bool,
            'is_staged': bool,
            'is_untracked': bool,
            'relative_path': str
        }
        """
        if not file_path:
            return cls._empty_file_status()

        cache_path = os.path.normcase(os.path.abspath(file_path))
        return cls.get_files_status([file_path]).get(
            cache_path,
            cls._empty_file_status(),
        )

    @classmethod
    def stage_file(cls, file_path):
        """Runs `git add <file_path>`."""
        repo_root = cls.get_repo_root(file_path)
        if not repo_root:
            return False, "Not in a Git repository."
        rel_path = os.path.relpath(file_path, repo_root)
        code, stdout, stderr = cls.run_git_cmd(['add', rel_path], cwd=repo_root)
        if code == 0:
            return True, "File staged successfully."
        return False, stderr or "Failed to stage file."

    @classmethod
    def unstage_file(cls, file_path):
        """Runs `git restore --staged <file_path>` or `git reset HEAD <file_path>`."""
        repo_root = cls.get_repo_root(file_path)
        if not repo_root:
            return False, "Not in a Git repository."
        rel_path = os.path.relpath(file_path, repo_root)
        code, stdout, stderr = cls.run_git_cmd(['restore', '--staged', rel_path], cwd=repo_root)
        if code != 0:
            # Fallback for older git versions
            code, stdout, stderr = cls.run_git_cmd(['reset', 'HEAD', rel_path], cwd=repo_root)
        if code == 0:
            return True, "File unstaged successfully."
        return False, stderr or "Failed to unstage file."

    @classmethod
    def discard_changes(cls, file_path):
        """Discards working tree modifications for file (`git checkout -- <file_path>`)."""
        repo_root = cls.get_repo_root(file_path)
        if not repo_root:
            return False, "Not in a Git repository."
        rel_path = os.path.relpath(file_path, repo_root)
        code, stdout, stderr = cls.run_git_cmd(['checkout', '--', rel_path], cwd=repo_root)
        if code != 0:
            code, stdout, stderr = cls.run_git_cmd(['restore', rel_path], cwd=repo_root)
        if code == 0:
            return True, "Discarded changes successfully."
        return False, stderr or "Failed to discard changes."

    @classmethod
    def commit_file(cls, file_path, message):
        """
        Commits file with the specified commit message.
        """
        repo_root = cls.get_repo_root(file_path)
        if not repo_root:
            return False, "Not in a Git repository."
        if not message or not message.strip():
            return False, "Commit message cannot be empty."

        rel_path = os.path.relpath(file_path, repo_root)
        # Ensure file is staged or commit directly
        cls.stage_file(file_path)
        code, stdout, stderr = cls.run_git_cmd(['commit', '-m', message.strip(), '--', rel_path], cwd=repo_root)
        if code == 0:
            return True, stdout or "Committed successfully."
        return False, stderr or stdout or "Failed to commit."

    @classmethod
    def get_head_file_temp_path(cls, file_path):
        """
        Writes the HEAD version of file_path to a temporary file and returns its temp file path.
        Useful for running external diff tools against HEAD version.
        """
        repo_root = cls.get_repo_root(file_path)
        if not repo_root:
            return None
        rel_path = os.path.relpath(file_path, repo_root)
        # git show HEAD:rel_path (converting Windows backslashes to forward slashes for git object path)
        git_rel_path = rel_path.replace('\\', '/')
        code, stdout, _ = cls.run_git_cmd(['show', f'HEAD:{git_rel_path}'], cwd=repo_root)
        if code != 0:
            return None

        basename = os.path.basename(file_path)
        temp_dir = tempfile.gettempdir()
        temp_path = os.path.join(temp_dir, f"HEAD_{basename}")
        with open(temp_path, 'w', encoding='utf-8', errors='replace') as f:
            f.write(stdout)
        return temp_path

    @classmethod
    def get_commit_file_temp_path(cls, file_path, commit_hash):
        """
        Writes the version of file_path at commit_hash to a temporary file and returns its temp file path.
        """
        repo_root = cls.get_repo_root(file_path)
        if not repo_root:
            return None
        rel_path = os.path.relpath(file_path, repo_root)
        git_rel_path = rel_path.replace('\\', '/')
        code, stdout, _ = cls.run_git_cmd(['show', f'{commit_hash}:{git_rel_path}'], cwd=repo_root)
        if code != 0:
            return None

        basename = os.path.basename(file_path)
        temp_dir = tempfile.gettempdir()
        short_hash = commit_hash[:7]
        temp_path = os.path.join(temp_dir, f"{short_hash}_{basename}")
        with open(temp_path, 'w', encoding='utf-8', errors='replace') as f:
            f.write(stdout)
        return temp_path

    @classmethod
    def get_file_history(cls, file_path, max_count=50):
        """
        Returns list of commit dicts touching file_path:
        [{'hash': str, 'short_hash': str, 'author': str, 'date': str, 'subject': str}]
        """
        history = []
        repo_root = cls.get_repo_root(file_path)
        if not repo_root:
            return history
        rel_path = os.path.relpath(file_path, repo_root)

        # Format: %H|%h|%an|%ad|%s (%ad with short date)
        fmt = '%H|%h|%an|%ad|%s'
        code, stdout, _ = cls.run_git_cmd(
            ['log', f'-n{max_count}', f'--pretty=format:{fmt}', '--date=short', '--', rel_path],
            cwd=repo_root
        )
        if code == 0 and stdout:
            for line in stdout.splitlines():
                parts = line.split('|', 4)
                if len(parts) == 5:
                    history.append({
                        'hash': parts[0],
                        'short_hash': parts[1],
                        'author': parts[2],
                        'date': parts[3],
                        'subject': parts[4]
                    })
        return history

import os
import shutil
from copy import deepcopy
from uuid import uuid4

from multi_script_editor import managers
from multi_script_editor.core.settings_model import SettingsModel
from multi_script_editor.core.json_store import locked_json, read_json, write_json

sessionFilename = 'pw_scriptEditor_session.json'
backupFilename = 'pw_scriptEditor_session_backup.json'
_UNSET = object()


def get_restored_modified_state(file_path, modified):
    return bool(file_path and modified)


def prepare_tabs_for_session_save(tabs):
    saved_tabs = []
    for tab in tabs:
        saved_tab = dict(tab)
        if not saved_tab.get('file_path'):
            saved_tab['modified'] = False
        saved_tabs.append(saved_tab)
    return saved_tabs


def get_session_editor_state(edit, loaded_text):
    if edit is None:
        return loaded_text, False
    if hasattr(edit, 'needs_loading_text'):
        return (
            edit.needs_loading_text or "",
            bool(getattr(edit, 'needs_loading_modified', False)),
        )
    return loaded_text, bool(edit.document().isModified())


class SessionModel(object):
    def __init__(self, settings_dir=None, *, read_only=False, dcc_version=_UNSET):
        self.read_only = read_only
        if settings_dir is None and not read_only:
            settings_model = SettingsModel()
        elif read_only:
            settings_model = SettingsModel(settings_dir=settings_dir, read_only=True)
        else:
            settings_model = SettingsModel(settings_dir=settings_dir)
        user_pref_folder = settings_model._get_user_pref_folder()
        if dcc_version is _UNSET:
            dcc_version = managers.get_dcc_version()
        self.dcc_version = dcc_version or None
        legacy_session_path = os.path.normpath(os.path.join(user_pref_folder, sessionFilename))
        self._legacy_session_path = legacy_session_path
        if self.dcc_version:
            versions_dir = os.path.join(user_pref_folder, 'versions')
            self.path = os.path.normpath(
                os.path.join(versions_dir, '{}_session.json'.format(self.dcc_version))
            )
            self._backup_path = os.path.normpath(
                os.path.join(versions_dir, '{}_session_backup.json'.format(self.dcc_version))
            )
        else:
            self.path = legacy_session_path
            self._backup_path = os.path.normpath(
                os.path.join(user_pref_folder, backupFilename)
            )
        self._sessions_folder = os.path.join(user_pref_folder, 'mse_sessions')
        self._session_snapshot = []
        if not self.read_only and not os.path.exists(self.path):
            with locked_json(self.path):
                if not os.path.exists(self.path):
                    if self.dcc_version and os.path.exists(legacy_session_path):
                        self._write_json(self.path, self._read_json(legacy_session_path, fallback=[]))
                    else:
                        self._write_json(self.path, [])

    def _read_json(self, path, fallback=None):
        if fallback is None:
            fallback = []
        if os.path.exists(path):
            try:
                return read_json(path)
            except Exception:
                if not self.read_only:
                    try:
                        shutil.copy2(path, path + '.corrupt')
                    except OSError:
                        pass
                return fallback
        return fallback

    def _write_json(self, path, data):
        write_json(path, data)
        return path

    def readSession(self):
        if self.read_only:
            source_path = self.path
            if (
                self.dcc_version
                and not os.path.exists(source_path)
                and os.path.exists(self._legacy_session_path)
            ):
                source_path = self._legacy_session_path
            session = self._normalize_session_tabs(self._read_json(source_path))
            self._session_snapshot = deepcopy(session)
            return session
        with locked_json(self.path):
            raw = self._read_json(self.path)
            session = self._normalize_session_tabs(raw)
            if session != raw:
                self._write_json(self.path, session)
        self._session_snapshot = deepcopy(session)
        return session

    def getSessionTabNames(self):
        if self.read_only:
            source_path = self.path
            if (
                self.dcc_version
                and not os.path.exists(source_path)
                and os.path.exists(self._legacy_session_path)
            ):
                source_path = self._legacy_session_path
            return [tab.get('name', '') for tab in self._read_json(source_path)]
        with locked_json(self.path):
            return [tab.get('name', '') for tab in self._read_json(self.path)]

    def writeSession(self, data):
        if self.read_only:
            raise OSError('Session model is read-only')
        local = self._with_session_ids(data)
        with locked_json(self.path):
            remote = self._normalize_session_tabs(self._read_json(self.path))
            merged = self._merge_session_tabs(
                self._session_snapshot,
                local,
                remote,
            )
            path = self._write_json(self.path, merged)
        self._session_snapshot = deepcopy(local)
        return path

    @staticmethod
    def _with_session_ids(tabs):
        result = []
        for tab in tabs:
            tab = dict(tab)
            tab.setdefault('session_id', uuid4().hex)
            result.append(tab)
        return result

    @classmethod
    def _normalize_session_tabs(cls, tabs):
        if any(not tab.get('session_id') for tab in tabs):
            tabs = cls._deduplicate_legacy_tabs(tabs)
        return cls._with_session_ids(tabs)

    @staticmethod
    def _tab_key(tab):
        file_path = tab.get('file_path')
        if file_path:
            return ('file', os.path.normcase(os.path.abspath(file_path)))
        return ('untitled', tab.get('name'), tab.get('text', ''))

    @classmethod
    def _deduplicate_legacy_tabs(cls, tabs):
        unique_tabs = []
        tab_keys = set()
        for tab in tabs:
            key = cls._tab_key(tab)
            if key not in tab_keys:
                tab_keys.add(key)
                unique_tabs.append(tab)
        return unique_tabs

    @classmethod
    def _merge_session_tabs(cls, base, local, remote):
        base_by_id = {tab.get('session_id'): tab for tab in base}
        local_ids = {tab['session_id'] for tab in local}
        removed_ids = set(base_by_id) - local_ids
        merged = {
            tab['session_id']: tab
            for tab in remote
            if tab['session_id'] not in removed_ids
        }
        for tab in local:
            session_id = tab['session_id']
            if session_id not in base_by_id or tab != base_by_id[session_id]:
                remote_tab = merged.get(session_id)
                base_tab = base_by_id.get(session_id)
                if (
                    remote_tab is not None
                    and base_tab is not None
                    and not base_tab.get('modified')
                    and not base_tab.get('text')
                    and (remote_tab.get('modified') or remote_tab.get('text'))
                    and not tab.get('modified')
                    and not tab.get('text')
                ):
                    merged_tab = dict(remote_tab)
                    for meta_key in ('active', 'line', 'column', 'scroll_v', 'folds', 'bookmarks'):
                        if meta_key in tab:
                            merged_tab[meta_key] = tab[meta_key]
                    merged[session_id] = merged_tab
                else:
                    merged[session_id] = tab
        ordered = [merged[tab['session_id']] for tab in local if tab['session_id'] in merged]
        ordered.extend(
            merged[tab['session_id']]
            for tab in remote
            if tab['session_id'] not in local_ids
            and tab['session_id'] in merged
        )
        return ordered

    # BACKUP METHODS (Auto-save)
    def getBackupPath(self):
        return self._backup_path

    def writeBackup(self, data):
        if self.read_only:
            raise OSError('Session model is read-only')
        path = self.getBackupPath()
        with locked_json(path):
            return self._write_json(path, data)

    def readBackup(self):
        return self._read_json(self.getBackupPath())

    def backupExists(self):
        return os.path.exists(self.getBackupPath())

    def removeBackup(self):
        if self.read_only:
            raise OSError('Session model is read-only')
        path = self.getBackupPath()
        with locked_json(path):
            if os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass

    # NAMED SESSIONS METHODS
    def getSessionsFolder(self):
        folder = self._sessions_folder
        if not self.read_only and not os.path.exists(folder):
            try:
                os.makedirs(folder)
            except OSError:
                pass
        return folder

    def listNamedSessions(self):
        folder = self.getSessionsFolder()
        if os.path.exists(folder):
            return sorted(
                os.path.splitext(f)[0]
                for f in os.listdir(folder)
                if f.endswith('.json')
            )
        return []

    @staticmethod
    def _validate_session_name(name):
        cleaned = str(name or '').strip()
        if (
            not cleaned
            or cleaned in ('.', '..')
            or '/' in cleaned
            or '\\' in cleaned
            or os.path.basename(cleaned) != cleaned
        ):
            raise ValueError('Invalid session name.')
        return cleaned

    def writeNamedSession(self, name, data):
        if self.read_only:
            raise OSError('Session model is read-only')
        name = self._validate_session_name(name)
        folder = self.getSessionsFolder()
        path = os.path.join(folder, "{0}.json".format(name))
        return self._write_json(path, data)

    def readNamedSession(self, name):
        name = self._validate_session_name(name)
        folder = self.getSessionsFolder()
        path = os.path.join(folder, "{0}.json".format(name))
        return self._read_json(path)

    def deleteNamedSession(self, name):
        if self.read_only:
            raise OSError('Session model is read-only')
        name = self._validate_session_name(name)
        folder = self.getSessionsFolder()
        path = os.path.join(folder, "{0}.json".format(name))
        if os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass

import os
import shutil
from copy import deepcopy

from multi_script_editor.vendor.Qt.QtGui import QFont
from multi_script_editor.core.json_store import locked_json, read_json, write_json


_USE_DEFAULT_FALLBACK = object()
_READ_FAILED = object()
_UNSET = object()

VERSION_SCOPED_KEYS = frozenset({
    # Appearance & DPI
    'theme',
    'font',
    'outFontSize',
    'randomize_custom_at_startup',
    'high_dpi_scaling',
    # Files & Explorer
    'recent_files',
    'explorer_current_path',
    # Startup script
    'startup_script_enabled',
    'startup_script_mode',
    'startup_script_path',
    'startup_script_code',
    # Window & dialog geometry
    'geometry',
    'maximized',
    'center',
    'splitter',
    'horizontal_splitter',
    'theme_editor_size',
    'shortcut_manager_size',
    'startup_script_dialog_size',
})


def settings_directory(owner=None):
    while owner is not None:
        directory = getattr(owner, 'settings_dir', None)
        if directory:
            return os.path.abspath(os.path.expanduser(os.fspath(directory)))
        parent = getattr(owner, 'p', None)
        if parent is None:
            getter = getattr(owner, 'parent', None)
            parent = getter() if callable(getter) else None
        owner = parent
    directory = os.environ.get('MSE_SETTINGS_DIR')
    return os.path.abspath(os.path.expanduser(directory)) if directory else None


def _is_isolated_owner(owner=None):
    while owner is not None:
        if getattr(owner, '_isolated', False):
            return True
        parent = getattr(owner, 'p', None)
        if parent is None:
            getter = getattr(owner, 'parent', None)
            parent = getter() if callable(getter) else None
        owner = parent
    return False


class SettingsModel:
    settings_filename = 'pw_scriptEditor_pref.json'
    _cached_settings = None
    _directory_caches = {}
    _version_caches = {}
    _migrated_dirs = set()
    VERSION_SCOPED_KEYS = VERSION_SCOPED_KEYS
    use_version_overrides = True
    fallback_settings = None
    sanitize_font_weights = True
    create_if_missing = True

    def __init__(self, settings_dir=None, owner=None, *, read_only=False, dcc_version=_UNSET):
        if not read_only and _is_isolated_owner(owner):
            read_only = True
        self.read_only = read_only
        if read_only:
            self.create_if_missing = False
        self.settings_dir = (os.path.abspath(os.path.expanduser(os.fspath(settings_dir)))
                             if settings_dir is not None else settings_directory(owner))
        if not self.use_version_overrides:
            self.dcc_version = None
        elif dcc_version is _UNSET:
            from multi_script_editor import managers
            self.dcc_version = managers.get_dcc_version()
        else:
            self.dcc_version = dcc_version or None
        self.path = self._get_settings_file_path()
        self.version_path = self._get_version_file_path()
        self._base_settings = None
        self._base_global_settings = None
        self._base_version_settings = None

    @staticmethod
    def _get_home_dir():
        user_home = os.path.expanduser('~')
        env_home = os.getenv('HOME')
        if os.name == 'nt' and env_home:
            norm_env = os.path.normcase(os.path.abspath(env_home))
            if os.path.basename(norm_env) in ('documents', 'my documents'):
                return user_home
        return env_home or user_home

    @staticmethod
    def _get_legacy_pref_folders(dcc_context, home):
        """Return candidate legacy settings directories ordered from newest to oldest."""
        roots = []
        if dcc_context == 'hou':
            try:
                import hou
                roots.append(hou.homeHoudiniDirectory())
            except Exception:
                pass
            env_dir = os.getenv('HOUDINI_USER_PREF_DIR')
            if env_dir:
                roots.append(env_dir)
        elif dcc_context == 'maya':
            env_dir = os.getenv('MAYA_APP_DIR')
            if env_dir:
                roots.append(env_dir)
        elif dcc_context == 'nuke':
            roots.append(os.path.join(home, '.nuke'))
        elif dcc_context == 'blender':
            try:
                import bpy
                cfg = bpy.utils.user_resource('CONFIG')
                if cfg:
                    roots.append(cfg)
            except Exception:
                pass
        else:
            roots.append(home)

        env_home = os.getenv('HOME')
        if home and home not in roots:
            roots.append(home)

        candidates = []
        from multi_script_editor import managers
        dcc_folder = managers.get_dcc_folder_name(dcc_context)
        if env_home and os.path.normcase(os.path.abspath(env_home)) != os.path.normcase(os.path.abspath(home)):
            candidates.append(os.path.join(env_home, 'mse_settings', dcc_folder))
        if home:
            candidates.append(os.path.join(home, 'mse_settings', dcc_folder))
        for root in roots:
            if not root:
                continue
            candidates.append(os.path.join(root, 'mse_settings'))
            candidates.append(root)
        return candidates

    @staticmethod
    def _copy_file_atomic(src, dst):
        dst_dir = os.path.dirname(dst)
        os.makedirs(dst_dir, exist_ok=True)
        with open(src, 'rb') as in_stream:
            data = in_stream.read()
        tmp_path = dst + '.migrate.tmp'
        with open(tmp_path, 'wb') as out_stream:
            out_stream.write(data)
        os.replace(tmp_path, dst)

    @classmethod
    def _merge_themes_into_shared_file(cls, shared_path, source_colors):
        """Merge missing custom themes into an existing shared themes file."""
        if not isinstance(source_colors, dict) or not source_colors or not os.path.isfile(shared_path):
            return
        with locked_json(shared_path):
            existing = read_json(shared_path)
            if not isinstance(existing, dict):
                return
            colors = existing.get('colors')
            if not isinstance(colors, dict):
                colors = {}
                existing['colors'] = colors
            added = False
            for name, value in source_colors.items():
                if name not in colors:
                    colors[name] = deepcopy(value)
                    added = True
            if added:
                write_json(shared_path, existing)
                norm_path = os.path.normcase(os.path.abspath(shared_path))
                stale_keys = [
                    key for key in ThemesModel._directory_caches
                    if key[0] is ThemesModel and len(key) == 3 and key[1] == norm_path
                ]
                for key in stale_keys:
                    ThemesModel._directory_caches.pop(key, None)
                last_ref = ThemesModel._directory_caches.get((ThemesModel, '_last_cached_ref'))
                if last_ref is not None and last_ref[1] == norm_path:
                    ThemesModel._cached_settings = None
                ThemesModel._file_signatures.pop(norm_path, None)

    @classmethod
    def _migrate_legacy_settings(cls, target_dir, dcc_context, home):
        """Copy legacy settings into the unified per-DCC folder without deleting originals."""
        os.makedirs(target_dir, exist_ok=True)
        target_abs = os.path.abspath(target_dir)

        files_to_copy = (
            'pw_scriptEditor_pref.json',
            'pw_scriptEditor_snippets.json',
            'pw_scriptEditor_themes.json',
            'pw_scriptEditor_file_states.json',
            'pw_scriptEditor_clipboard.json',
            'pw_scriptEditor_session.json',
            'pw_scriptEditor_session_backup.json',
        )
        folders_to_copy = (
            'mse_sessions',
            'shortcut_profiles',
        )

        for candidate in cls._get_legacy_pref_folders(dcc_context, home):
            if not candidate or os.path.abspath(candidate) == target_abs:
                continue
            if not os.path.isdir(candidate):
                continue
            for filename in files_to_copy:
                src = os.path.join(candidate, filename)
                dst = os.path.join(target_dir, filename)
                if os.path.isfile(src) and not os.path.exists(dst):
                    copied = False
                    try:
                        with locked_json(dst):
                            if not os.path.exists(dst):
                                cls._copy_file_atomic(src, dst)
                                copied = True
                    except Exception:
                        pass
                    if copied and filename in ('pw_scriptEditor_themes.json', 'pw_scriptEditor_pref.json'):
                        shared_themes_path = os.path.join(home, '.config', 'mse', ThemesModel.settings_filename)
                        if os.path.isfile(shared_themes_path):
                            try:
                                copied_data = read_json(dst)
                                if isinstance(copied_data, dict) and copied_data.get('colors'):
                                    cls._merge_themes_into_shared_file(shared_themes_path, copied_data['colors'])
                            except Exception:
                                pass
            for foldername in folders_to_copy:
                src = os.path.join(candidate, foldername)
                dst = os.path.join(target_dir, foldername)
                if os.path.isdir(src) and not os.path.exists(dst):
                    try:
                        shutil.copytree(src, dst, dirs_exist_ok=True)
                    except Exception:
                        pass

    def _get_user_pref_folder(self):
        if self.settings_dir is not None:
            return self.settings_dir
        from multi_script_editor import managers
        home = self._get_home_dir()
        dcc_folder = managers.get_dcc_folder_name()
        mse_settings_dir = os.path.join(home, '.config', 'mse', dcc_folder)

        if not self.read_only and mse_settings_dir not in SettingsModel._migrated_dirs:
            SettingsModel._migrated_dirs.add(mse_settings_dir)
            try:
                self._migrate_legacy_settings(mse_settings_dir, managers.context, home)
            except Exception:
                pass

        return mse_settings_dir

    def _get_settings_file_path(self):
        path = os.path.normpath(os.path.join(self._get_user_pref_folder(), self.settings_filename)).replace('\\', '/')
        if self.create_if_missing and not os.path.exists(path):
            with locked_json(path):
                if not os.path.exists(path):
                    write_json(path, self.get_defaults())
        return path

    def _get_version_file_path(self):
        if not self.use_version_overrides or not self.dcc_version:
            return None
        return os.path.normpath(
            os.path.join(self._get_user_pref_folder(), 'versions', '{}.json'.format(self.dcc_version))
        ).replace('\\', '/')

    def _sanitize_font_weights(self, data):
        try:
            normal_weight = int(getattr(QFont, 'Normal', getattr(QFont.Weight, 'Normal', 50)))
        except Exception:
            normal_weight = 50

        def convert_weight(w):
            if w in (-1, 1, 1.0):
                return w
            if normal_weight == 400:
                if w <= 99:
                    if w <= 25:
                        return 300
                    if w <= 50:
                        return 400
                    if w <= 63:
                        return 600
                    if w <= 75:
                        return 700
                    return 900
            elif normal_weight == 50:
                if w > 99:
                    if w <= 300:
                        return 25
                    if w <= 500:
                        return 50
                    if w <= 600:
                        return 63
                    if w <= 700:
                        return 75
                    return 87
            return w

        def traverse(obj):
            if isinstance(obj, dict):
                if 'weight' in obj and isinstance(obj['weight'], int):
                    obj['weight'] = convert_weight(obj['weight'])
                for v in obj.values():
                    traverse(v)
            elif isinstance(obj, list):
                for v in obj:
                    traverse(v)

        traverse(data)

    def _cache_key(self):
        norm_path = os.path.normcase(os.path.abspath(self.path))
        return (type(self), norm_path, self.version_path)

    def _get_cache(self):
        if self.settings_dir is None and self.version_path is None:
            class_cached = type(self)._cached_settings
            if class_cached is not None:
                norm_path = os.path.normcase(os.path.abspath(self.path))
                last_ref = self._directory_caches.get((type(self), '_last_cached_ref'))
                if last_ref is None or class_cached is not last_ref[0] or last_ref[1] == norm_path:
                    return class_cached
        return self._directory_caches.get(self._cache_key())

    def _set_cache(self, data, version_data=None):
        key = self._cache_key()
        self._directory_caches[key] = data
        if self.settings_dir is None and self.version_path is None:
            type(self)._cached_settings = data
            self._directory_caches[(type(self), '_last_cached_ref')] = (data, key[1])
        if version_data is not None:
            self._version_caches[key] = deepcopy(version_data)

    def _invalidate_sibling_caches(self):
        norm_path = os.path.normcase(os.path.abspath(self.path))
        current_key = self._cache_key()
        stale_keys = [
            key for key in self._directory_caches
            if key[0] is type(self) and len(key) == 3 and key[1] == norm_path and key != current_key
        ]
        for key in stale_keys:
            self._directory_caches.pop(key, None)
            self._version_caches.pop(key, None)
        if self.settings_dir is not None or self.version_path is not None:
            last_ref = self._directory_caches.get((type(self), '_last_cached_ref'))
            if last_ref is not None and last_ref[1] == norm_path:
                type(self)._cached_settings = None

    @staticmethod
    def _next_base_dict(local, merged):
        next_base = {}
        for key, value in merged.items():
            if key in local and local[key] != value:
                next_base[key] = deepcopy(local[key])
            else:
                next_base[key] = deepcopy(value)
        return next_base

    def _fallback_data(self):
        if self.fallback_settings is not None:
            return deepcopy(self.fallback_settings)
        return self.get_defaults()

    def _read_json_at(self, path, fallback=_USE_DEFAULT_FALLBACK):
        if os.path.exists(path) and os.path.isfile(path):
            try:
                data = read_json(path)
                if self.sanitize_font_weights:
                    self._sanitize_font_weights(data)
                return data
            except Exception:
                pass
        return self._fallback_data() if fallback is _USE_DEFAULT_FALLBACK else fallback

    def _read_json_file(self, fallback=_USE_DEFAULT_FALLBACK):
        return self._read_json_at(self.path, fallback=fallback)

    def _write_json_file(self, data):
        write_json(self.path, data)

    def _read_combined_and_version(self):
        global_data = self._read_json_file()
        if not self.version_path:
            return global_data, {}
        raw_version = self._read_json_at(self.version_path, fallback={})
        if not isinstance(raw_version, dict):
            return global_data, {}
        version_data = {
            k: deepcopy(v) for k, v in raw_version.items()
            if k in self.VERSION_SCOPED_KEYS
        }
        combined = deepcopy(global_data)
        combined.update(deepcopy(version_data))
        return combined, version_data

    def read_settings_from_disk(self):
        combined, _ = self._read_combined_and_version()
        return combined

    def read_settings(self):
        cached = self._get_cache()
        if cached is not None:
            self._base_settings = deepcopy(cached)
            if self.version_path:
                self._base_global_settings = {
                    k: deepcopy(v) for k, v in cached.items()
                    if k not in self.VERSION_SCOPED_KEYS
                }
                self._base_version_settings = deepcopy(
                    self._version_caches.get(self._cache_key(), {})
                )
            return cached
        data, version_data = self._read_combined_and_version()
        if not self.read_only or os.path.exists(self.path):
            self._set_cache(data, version_data if self.version_path else None)
        self._base_settings = deepcopy(data)
        if self.version_path:
            self._base_global_settings = {
                k: deepcopy(v) for k, v in data.items()
                if k not in self.VERSION_SCOPED_KEYS
            }
            self._base_version_settings = deepcopy(version_data)
        return data

    def write_settings(self, data):
        if self.read_only:
            raise OSError('Settings model is read-only')
        if not self.version_path:
            with locked_json(self.path):
                base = self._base_settings
                if base is None:
                    base = self.read_settings_from_disk()
                merged = self._merge_settings(
                    base,
                    data,
                    self.read_settings_from_disk(),
                )
                self._write_json_file(merged)
            self._set_cache(merged)
            self._invalidate_sibling_caches()
            self._base_settings = self._next_base_dict(data, merged)
            return

        local_global = {
            k: v for k, v in data.items()
            if k not in self.VERSION_SCOPED_KEYS
        }
        local_version = {
            k: v for k, v in data.items()
            if k in self.VERSION_SCOPED_KEYS
        }

        with locked_json(self.path), locked_json(self.version_path):
            remote_raw = self._read_json_file()
            remote_global = {
                k: v for k, v in remote_raw.items()
                if k not in self.VERSION_SCOPED_KEYS
            }
            base_global = (
                self._base_global_settings
                if self._base_global_settings is not None
                else remote_global
            )
            merged_global_only = self._merge_settings(
                base_global,
                local_global,
                remote_global,
            )
            # Preserve existing fallback values for version-scoped keys so new versions inherit defaults.
            final_global = {
                k: deepcopy(v) for k, v in remote_raw.items()
                if k in self.VERSION_SCOPED_KEYS
            }
            final_global.update(merged_global_only)

            remote_version_raw = self._read_json_at(self.version_path, fallback={})
            remote_version = (
                {k: v for k, v in remote_version_raw.items() if k in self.VERSION_SCOPED_KEYS}
                if isinstance(remote_version_raw, dict)
                else {}
            )
            base_version = (
                self._base_version_settings
                if self._base_version_settings is not None
                else remote_version
            )
            merged_version = self._merge_settings(
                base_version,
                local_version,
                remote_version,
            )

            self._write_json_file(final_global)
            write_json(self.version_path, merged_version)

        combined = deepcopy(final_global)
        combined.update(deepcopy(merged_version))
        self._set_cache(combined, merged_version)
        self._invalidate_sibling_caches()
        self._base_settings = self._next_base_dict(data, combined)
        self._base_global_settings = self._next_base_dict(local_global, merged_global_only)
        self._base_version_settings = self._next_base_dict(local_version, merged_version)

    @classmethod
    def _merge_settings(cls, base, local, remote):
        if not all(isinstance(value, dict) for value in (base, local, remote)):
            return deepcopy(local if local != base else remote)
        merged = {}
        for key in set(base) | set(local) | set(remote):
            if key not in local:
                if key not in base and key in remote:
                    merged[key] = deepcopy(remote[key])
                continue
            if key not in base:
                merged[key] = deepcopy(local[key])
            elif key not in remote:
                merged[key] = deepcopy(local[key])
            else:
                merged[key] = cls._merge_settings(
                    base[key], local[key], remote[key]
                )
        return merged

    @staticmethod
    def get_defaults():
        return dict(geometry=None,
                    outFontSize=8,
                    wrap=True,
                    out_wrap=True,
                    echo_execute=True,
                    clear_execute=False,
                    always_ontop=False,
                    high_dpi_scaling=False,
                    show_whitespace=True,
                    highlight_all_occurrences=True,
                    font={"family": "monospace", "pointSize": 12, "weight": 1, "italic": False},
                    recent_files=[],
                    recent_commands=[],
                    randomize_custom_at_startup=False,
                    startup_script_enabled=False,
                    startup_script_mode="file",
                    startup_script_path="",
                    startup_script_code="",
                    startup_script_dialog_size=None,
                    quick_tab_switching=True,
                    auto_close_delimiters=True,
                    diff_tool_path="",
                    maya_log_enabled=True,
                    maya_log_levels=dict(
                        history=True,
                        result=True,
                        info=True,
                        warning=True,
                        error=True,
                        stack_trace=True,
                    ),
                    dcc_log_settings={},
                    )


class SnippetsModel(SettingsModel):
    settings_filename = 'pw_scriptEditor_snippets.json'
    _cached_settings = None
    use_version_overrides = False
    fallback_settings = {'snippets': {}}
    sanitize_font_weights = False
    create_if_missing = False

    def read_settings(self):
        data = self.read_settings_from_disk()
        self._base_settings = deepcopy(data)
        return data

    @staticmethod
    def get_defaults():
        # Host adapters import the editor, so resolve managers after module loading.
        from multi_script_editor import managers

        defaults = dict(
            snippets={
                # "Python: Main block": 'if __name__ == "__main__":\n    # Main code here\n    pass',
                # "Python: Class Template": "class MyClass(object):\n    def __init__(self):\n        super(MyClass, self).__init__()\n        pass",
                "Qt: Basic Window": 'from multi_script_editor.vendor.Qt.QtWidgets import QMainWindow\n\n\nclass MyWindow(QMainWindow):\n    def __init__(self, parent=None):\n        super(MyWindow, self).__init__(parent)\n        self.setWindowTitle("My UI")\n        self.resize(400, 300)\n\n\nif __name__ == "__main__":\n    win = MyWindow(self_main)\n    win.show()',
            }
        )

        host_snippets = {
            'maya': ('Maya: Basic Scene', '''import maya.cmds as cmds

sphere = cmds.polySphere(name="example_sphere")[0]
camera = cmds.camera(name="example_camera")[0]
cmds.move(0, 0, 6, camera)
light = cmds.pointLight(name="example_light")
cmds.move(3, 4, 3, light)
'''),
            'nuke': ('Nuke: Basic Scene', '''import nuke

sphere = nuke.nodes.Sphere()
camera = nuke.nodes.Camera2()
camera["translate"].setValue([0, 0, 6])
light = nuke.nodes.Light2()
light["translate"].setValue([3, 4, 3])
'''),
            'hou': ('Houdini: Basic Scene', '''import hou

obj = hou.node("/obj")
geometry = obj.createNode("geo", "example_sphere", run_init_scripts=False)
sphere = geometry.createNode("sphere")
sphere.setDisplayFlag(True)
sphere.setRenderFlag(True)
camera = obj.createNode("cam", "example_camera")
camera.parmTuple("t").set((0, 0, 6))
light = obj.createNode("hlight", "example_light")
light.parmTuple("t").set((3, 4, 3))
geometry.moveToGoodPosition()
camera.moveToGoodPosition()
light.moveToGoodPosition()
'''),
            'blender': ('Blender: Basic Scene', '''import bpy

bpy.ops.mesh.primitive_uv_sphere_add(location=(0, 0, 0))
sphere = bpy.context.object
bpy.ops.object.camera_add(location=(0, 0, 6))
camera = bpy.context.object
bpy.context.scene.camera = camera
bpy.ops.object.light_add(type="POINT", location=(3, 4, 3))
light = bpy.context.object
light.data.energy = 1000
'''),
        }
        snippet = host_snippets.get(managers.context)
        if snippet is not None:
            name, code = snippet
            defaults['snippets'][name] = code
        return defaults

class FileStateModel(SettingsModel):
    settings_filename = 'pw_scriptEditor_file_states.json'
    _cached_settings = None
    use_version_overrides = False
    fallback_settings = {}
    sanitize_font_weights = False
    create_if_missing = False

    def migrate_file_state(self, path, bookmarks, folds):
        if self.read_only:
            return
        key = os.path.normcase(os.path.abspath(os.fspath(path)))
        with locked_json(self.path):
            data = self.read_settings_from_disk()
            if key not in data:
                data[key] = {'bookmarks': bookmarks, 'folds': folds}
                self._write_json_file(data)

    def read_file_state(self, path):
        key = os.path.normcase(os.path.abspath(os.fspath(path)))
        state = self.read_settings_from_disk().get(key)
        self._file_state_base = deepcopy(state or {'bookmarks': '', 'folds': ''})
        return state

    def write_file_state(self, path, bookmarks, folds):
        if self.read_only:
            return
        key = os.path.normcase(os.path.abspath(os.fspath(path)))
        with locked_json(self.path):
            data = self.read_settings_from_disk()
            local = {'bookmarks': bookmarks, 'folds': folds}
            base = getattr(self, '_file_state_base', {})
            data[key] = self._merge_settings(base, local, data.get(key, {}))
            self._write_json_file(data)
        self._file_state_base = deepcopy(local)


class ThemesModel(SettingsModel):
    settings_filename = 'pw_scriptEditor_themes.json'
    _cached_settings = None
    _file_signatures = {}
    use_version_overrides = False
    create_if_missing = False

    def _get_user_pref_folder(self):
        if self.settings_dir is not None:
            return self.settings_dir
        home = self._get_home_dir()
        return os.path.join(home, '.config', 'mse')

    def _get_file_signature(self):
        try:
            st = os.stat(self.path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _record_file_signature(self):
        norm_path = os.path.normcase(os.path.abspath(self.path))
        type(self)._file_signatures[norm_path] = self._get_file_signature()

    def _collect_per_dcc_themes(self):
        pref_model = SettingsModel(read_only=self.read_only)
        current_dcc_dir = os.path.abspath(pref_model._get_user_pref_folder())
        shared_root = os.path.abspath(self._get_user_pref_folder())

        candidate_dirs = []
        seen = set()
        if os.path.isdir(current_dcc_dir):
            norm_current = os.path.normcase(current_dcc_dir)
            seen.add(norm_current)
            candidate_dirs.append(current_dcc_dir)

        if os.path.isdir(shared_root):
            try:
                entries = sorted(os.listdir(shared_root))
            except OSError:
                entries = []
            for entry in entries:
                full_path = os.path.abspath(os.path.join(shared_root, entry))
                if not os.path.isdir(full_path):
                    continue
                norm_entry = os.path.normcase(full_path)
                if norm_entry in seen:
                    continue
                seen.add(norm_entry)
                candidate_dirs.append(full_path)

        merged_colors = {}
        for folder in candidate_dirs:
            for filename in (self.settings_filename, SettingsModel.settings_filename):
                candidate_path = os.path.join(folder, filename)
                candidate_data = self._read_json_at(candidate_path, fallback=_READ_FAILED)
                if candidate_data is _READ_FAILED or not isinstance(candidate_data, dict):
                    continue
                colors = candidate_data.get('colors')
                if not isinstance(colors, dict):
                    continue
                for theme_name, theme_value in colors.items():
                    merged_colors.setdefault(theme_name, deepcopy(theme_value))
        return merged_colors

    def read_settings(self):
        cached = self._get_cache()
        if cached is not None:
            norm_path = os.path.normcase(os.path.abspath(self.path))
            if self._get_file_signature() == type(self)._file_signatures.get(norm_path):
                self._base_settings = deepcopy(cached)
                return cached

        data = self._read_json_file(fallback=_READ_FAILED)
        if data is not _READ_FAILED:
            self._set_cache(data)
            self._record_file_signature()
            self._base_settings = deepcopy(data)
            return self._get_cache()

        if self.settings_dir is not None:
            # Migration from pw_scriptEditor_pref.json inside explicit settings_dir
            pref_model = SettingsModel(settings_dir=self.settings_dir, read_only=self.read_only)
            pref_settings = pref_model.read_settings()
            if 'colors' in pref_settings:
                data = {'colors': pref_settings['colors']}
                if not self.read_only:
                    with locked_json(self.path):
                        existing = self._read_json_file(fallback=_READ_FAILED)
                        if existing is _READ_FAILED:
                            self._write_json_file(data)
                            migrated = data
                        else:
                            migrated = existing
                    self._set_cache(migrated)
                    self._record_file_signature()
                    self._base_settings = deepcopy(migrated)
                    return migrated
                return data
            return self.get_defaults()

        # Migration from per-DCC folders into shared ~/.config/mse/pw_scriptEditor_themes.json
        merged_colors = self._collect_per_dcc_themes()
        if merged_colors:
            data = {'colors': merged_colors}
            if not self.read_only:
                with locked_json(self.path):
                    existing = self._read_json_file(fallback=_READ_FAILED)
                    if existing is _READ_FAILED:
                        self._write_json_file(data)
                        migrated = data
                    else:
                        migrated = existing
                self._set_cache(migrated)
                self._record_file_signature()
                self._base_settings = deepcopy(migrated)
                return migrated
            return data

        return self.get_defaults()

    def write_settings(self, data):
        super().write_settings(data)
        self._record_file_signature()

    @staticmethod
    def get_defaults():
        return dict(colors={})


class ClipboardModel(SettingsModel):
    settings_filename = 'pw_scriptEditor_clipboard.json'
    _cached_settings = None
    use_version_overrides = False
    fallback_settings = {'history': []}
    sanitize_font_weights = False
    create_if_missing = False

    @staticmethod
    def get_defaults():
        return dict(history=[])


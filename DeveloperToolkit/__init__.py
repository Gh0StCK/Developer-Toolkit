bl_info = {
    "name": "Developer Toolkit",
    "blender": (5, 1, 0),
    "category": "Development",
    "author": "Stanislav Kolesnikov",
    "version": (1, 1, 0),
    "description": "Инструменты для разработки аддонов Blender. Перезагрузка аддонов из исходников без ручного ZIP.",
    "location": "View 3D > Sidebar > Dev",
}

import bpy
import ast
import os
import sys
import zipfile
import tempfile
import datetime
import pathlib
from itertools import count

from bpy.props import (
    StringProperty,
    BoolProperty,
    IntProperty,
    EnumProperty,
    PointerProperty,
    CollectionProperty,
)
from bpy.types import Operator, Panel, PropertyGroup, UIList


# ------------------------- УТИЛИТЫ -------------------------

_NEVER_RELOADED = "Еще не перезагружался"

def _blender_remove_addon(module: str):
    """Отключить и удалить аддон из Blender по имени модуля."""
    if module in bpy.context.preferences.addons:
        try:
            bpy.ops.preferences.addon_disable(module=module)
        except Exception:
            pass
    try:
        bpy.ops.preferences.addon_remove(module=module)
    except Exception:
        pass


def force_full_ui_refresh():
    """Принудительно обновить интерфейс Blender (все области/регионы)."""
    wm = bpy.context.window_manager
    if not wm:
        return
    for window in wm.windows:
        screen = window.screen
        if not screen:
            continue
        for area in screen.areas:
            if area.type in {'VIEW_3D', 'PROPERTIES', 'OUTLINER', 'TEXT_EDITOR'}:
                area.tag_redraw()
            for region in area.regions:
                region.tag_redraw()


def clear_python_console(context):
    """Очистить Python-консоль, если она доступна в текущем UI."""
    window = getattr(context, "window", None)
    if not window or not window.screen:
        return

    console_area = next((a for a in window.screen.areas if a.type == 'CONSOLE'), None)
    if not console_area:
        return

    console_region = next((r for r in console_area.regions if r.type == 'WINDOW'), None)
    if not console_region:
        return

    with context.temp_override(window=window, area=console_area, region=console_region):
        bpy.ops.console.clear()


def safe_delete_attr(obj, attr_name: str):
    """Удалить атрибут, если он существует."""
    if hasattr(obj, attr_name):
        delattr(obj, attr_name)


def get_addon_item(context, index):
    """Вернуть элемент списка аддонов по индексу или None."""
    addons = context.scene.dev_toolkit_addons
    if 0 <= index < len(addons):
        return addons[index]
    return None


def validate_addon_path(path: str) -> tuple[bool, str]:
    """Проверить, что путь существует и содержит __init__.py."""
    if not path:
        return False, "Путь к исходникам не задан."
    if not os.path.exists(path):
        return False, f"Путь не существует: {path}"
    init_file = os.path.join(path, "__init__.py")
    if not os.path.exists(init_file):
        return False, f"Файл __init__.py не найден в {path}"
    return True, ""


def read_addon_bl_info(addon_path: str):
    """Прочитать словарь bl_info из __init__.py аддона."""
    init_file = os.path.join(addon_path, "__init__.py")
    try:
        with open(init_file, "r", encoding="utf-8") as f:
            source = f.read()
        tree = ast.parse(source, filename=init_file)
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "bl_info":
                    data = ast.literal_eval(node.value)
                    if isinstance(data, dict):
                        return data
        return None
    except Exception:
        return None


def read_addon_display_name(addon_path: str, fallback: str) -> str:
    """Прочитать bl_info['name'] из __init__.py аддона."""
    info = read_addon_bl_info(addon_path)
    if isinstance(info, dict):
        value = info.get("name")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return fallback


def get_addon_source_stamp(addon_path: str) -> str:
    """Вернуть штамп __init__.py для детекции изменений."""
    init_file = os.path.join(addon_path, "__init__.py")
    try:
        return str(os.stat(init_file).st_mtime_ns)
    except Exception:
        return ""


def get_addon_identity_from_info(info, fallback_name: str) -> str:
    """Вернуть идентичность аддона из словаря bl_info: name+author."""
    if not isinstance(info, dict):
        return f"name:{(fallback_name or '').strip()}|author:"
    name = info.get("name")
    author = info.get("author")
    norm_name = (name.strip() if isinstance(name, str) else (fallback_name or "")).strip()
    norm_author = (author.strip() if isinstance(author, str) else "").strip()
    return f"name:{norm_name}|author:{norm_author}"


def get_addon_identity(addon_path: str, fallback_name: str) -> str:
    """Прочитать bl_info и вернуть идентичность аддона."""
    return get_addon_identity_from_info(read_addon_bl_info(addon_path), fallback_name)


def sanitize_module_name(raw_name: str, fallback: str = "addon") -> str:
    """Сделать безопасное имя модуля: убрать пробелы и недопустимые символы, сохранить регистр."""
    cleaned = "".join(ch for ch in (raw_name or "") if ch.isalnum() or ch == "_")
    if not cleaned:
        cleaned = fallback
    return cleaned


def make_unique_module_name(context, base_name: str) -> str:
    """Вернуть уникальное имя модуля среди уже добавленных аддонов."""
    existing = {item.name for item in context.scene.dev_toolkit_addons}
    if base_name not in existing:
        return base_name
    for idx in count(2):
        candidate = f"{base_name}{idx}"
        if candidate not in existing:
            return candidate


class AddonValidator:
    """Валидатор и фабрика элементов списка аддонов."""

    @staticmethod
    def validate_addon_data(addon_module: str, addon_path: str, context) -> tuple[bool, str]:
        """Проверка корректности данных перед добавлением в список."""
        if not addon_module:
            return False, "Введите имя модуля аддона."
        ok, err = validate_addon_path(addon_path)
        if not ok:
            return False, err
        normalized_path = os.path.normcase(os.path.normpath(addon_path))
        for item in context.scene.dev_toolkit_addons:
            if os.path.normcase(os.path.normpath(item.path)) == normalized_path:
                return False, "Эта папка уже добавлена в список."
            if item.name == addon_module:
                return False, f"Аддон с модулем '{addon_module}' уже в списке."
        return True, ""

    @staticmethod
    def create_addon_item(context, addon_module: str, addon_path: str, display_name: str):
        """Создать новый элемент списка аддонов."""
        item = context.scene.dev_toolkit_addons.add()
        item.name = addon_module
        item.display_name = display_name
        item.path = addon_path
        item.is_enabled = addon_module in context.preferences.addons
        item.auto_reload = True
        item.last_reload = _NEVER_RELOADED
        item.source_stamp = get_addon_source_stamp(addon_path)
        item.source_identity = get_addon_identity(addon_path, display_name)
        item.identity_mismatch = False
        return item


def update_module_names(self, context):
    """Пересчитать имена модулей всех аддонов при смене режима."""
    used_names = set()
    for item in context.scene.dev_toolkit_addons:
        if not item.path:
            continue
        old_name = item.name
        folder_module = ''.join(
            c for c in os.path.basename(item.path) if (c.isalnum() or c == '_')
        ) or "addon"
        display = item.display_name or read_addon_display_name(item.path, folder_module)
        if self.module_name_mode == 'BL_INFO':
            base = sanitize_module_name(display, fallback=folder_module)
        else:
            base = sanitize_module_name(folder_module, fallback="addon")
        candidate = base
        idx = 2
        while candidate in used_names:
            candidate = f"{base}{idx}"
            idx += 1
        used_names.add(candidate)

        if old_name and old_name != candidate:
            item.prev_name = old_name
            item.is_enabled = False
            item.last_reload = _NEVER_RELOADED

        item.name = candidate
    force_full_ui_refresh()


# ------------------------- ДАННЫЕ -------------------------

class AddonDevToolkitSettings(PropertyGroup):
    """Настройки Developer Toolkit."""
    autosave_on_reload: BoolProperty(
        name="Автосохранение",
        description="Автоматически сохранять файл перед перезагрузкой аддона",
        default=True,
    )
    clear_console: BoolProperty(
        name="Очистка консоли",
        description="Очищать консоль Python перед перезагрузкой",
        default=True,
    )
    module_name_mode: EnumProperty(
        name="Как назвать папку в Blender",
        description="Выберите, как формировать внутреннее имя аддона при установке",
        items=[
            ('BL_INFO', "Авто (рекомендуется)", "Берет название из аддона и делает безопасное имя без пробелов"),
            ('FOLDER', "Как у выбранной папки", "Использует имя выбранной папки"),
        ],
        default='BL_INFO',
        update=update_module_names,
    )


class AddonItem(PropertyGroup):
    """Элемент списка аддонов."""
    name: StringProperty(
        name="Имя модуля",
        description="Техническое имя модуля (используется для включения/отключения)",
        default="",
    )
    display_name: StringProperty(
        name="Имя аддона",
        description="Отображаемое название из bl_info['name']",
        default="",
    )
    path: StringProperty(
        name="Путь к исходникам",
        description="Полный путь к директории с исходниками аддона",
        default="",
        subtype='DIR_PATH',
    )
    is_enabled: BoolProperty(
        name="Активен",
        description="Аддон активен в Blender",
        default=False,
    )
    auto_reload: BoolProperty(
        name="Автообновление",
        description="Включить аддон в массовое обновление",
        default=True,
    )
    last_reload: StringProperty(
        name="Последняя перезагрузка",
        description="Время последней перезагрузки аддона",
        default="",
    )
    prev_name: StringProperty(
        name="Предыдущее имя модуля",
        description="Имя модуля до смены режима, используется для удаления старой установки",
        default="",
    )
    source_stamp: StringProperty(
        name="Штамп исходников",
        description="Внутренний штамп для определения изменений __init__.py",
        default="",
    )
    source_identity: StringProperty(
        name="Идентичность исходника",
        description="Внутренний идентификатор аддона (name+author из bl_info)",
        default="",
    )
    identity_mismatch: BoolProperty(
        name="Конфликт идентичности",
        description="В папке обнаружен другой аддон",
        default=False,
    )


# ------------------------- ОПЕРАТОРЫ -------------------------

class DEV_OT_AddAddon(Operator):
    """Добавить аддон в список для разработки."""
    bl_idname = "dev.add_addon"
    bl_label = "Добавить папку аддона"
    bl_description = "Добавить директорию аддона в список для быстрой перезагрузки"
    bl_options = {'UNDO'}

    filepath: StringProperty(
        name="Путь к исходникам",
        description="Полный путь к директории с исходниками аддона",
        default="",
        subtype='DIR_PATH',
    )
    directory: StringProperty(name="Директория", subtype='DIR_PATH')
    filter_folder: BoolProperty(default=True, options={'HIDDEN'})

    def invoke(self, context, event):
        self.filepath = ""
        self.directory = ""
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        normalized_path = os.path.normpath(self.filepath or self.directory or "")
        folder_module = ''.join(
            c for c in os.path.basename(normalized_path) if (c.isalnum() or c == '_')
        )

        if not folder_module:
            self.report({'ERROR'}, "Не удалось определить имя модуля из имени папки")
            return {'CANCELLED'}

        display_name = read_addon_display_name(normalized_path, folder_module)
        settings = context.scene.dev_toolkit_settings

        if settings.module_name_mode == 'BL_INFO':
            base_module = sanitize_module_name(display_name, fallback=folder_module)
        else:
            base_module = sanitize_module_name(folder_module, fallback="addon")

        addon_module = make_unique_module_name(context, base_module)

        is_valid, error_message = AddonValidator.validate_addon_data(
            addon_module, normalized_path, context
        )
        if not is_valid:
            self.report({'ERROR'}, error_message)
            return {'CANCELLED'}

        AddonValidator.create_addon_item(context, addon_module, normalized_path, display_name)
        # Автовыбор нового аддона в списке
        context.scene.dev_toolkit_addon_index = len(context.scene.dev_toolkit_addons) - 1
        force_full_ui_refresh()
        self.report({'INFO'}, f"Аддон {display_name} добавлен в список (модуль: {addon_module})")
        return {'FINISHED'}


class DEV_OT_RemoveAddon(Operator):
    """Удалить аддон из списка."""
    bl_idname = "dev.remove_addon"
    bl_label = "Удалить из списка"
    bl_description = "Удалить аддон из списка отслеживания (файлы на диске не удаляются)"
    bl_options = {'REGISTER', 'UNDO'}

    addon_index: IntProperty()

    def execute(self, context):
        addons = context.scene.dev_toolkit_addons
        if 0 <= self.addon_index < len(addons):
            addon = addons[self.addon_index]
            addon_name = addon.display_name or addon.name
            for module in {n for n in (addon.prev_name, addon.name) if n}:
                _blender_remove_addon(module)
            addons.remove(self.addon_index)
            if context.scene.dev_toolkit_addon_index >= len(addons):
                context.scene.dev_toolkit_addon_index = max(0, len(addons) - 1)
            self.report({'INFO'}, f"Аддон {addon_name} удален из списка")
            force_full_ui_refresh()
            return {'FINISHED'}
        self.report({'ERROR'}, "Неверный индекс аддона")
        return {'CANCELLED'}


class DEV_OT_ReloadAddon(Operator):
    """Перезагрузить аддон из исходников."""
    bl_idname = "dev.reload_addon"
    bl_label = "Перезагрузить аддон"
    bl_description = "Переустановить аддон из исходников и включить его в Blender"
    bl_options = {'REGISTER', 'UNDO'}

    addon_index: IntProperty()
    skip_unregister: BoolProperty(
        default=False,
        description="Пропустить отключение аддона (полезно при ошибках)",
    )

    # ---- вспомогательные методы ----

    def create_zip(self, source_dir: str, addon_name: str, zip_path: str) -> bool:
        """Создать ZIP-архив из директории с исходниками."""
        src = pathlib.Path(source_dir)
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for p in src.rglob("*"):
                if p.is_dir():
                    continue
                if "__pycache__" in p.parts or ".git" in p.parts:
                    continue
                if p.suffix in {".pyc", ".tmp"}:
                    continue
                rel = p.relative_to(src)
                arc = os.path.join(addon_name, str(rel))
                zf.write(str(p), arc)
        return os.path.exists(zip_path)

    def clean_addon_modules(self, addon_name: str):
        """Удалить модули аддона из sys.modules, аккуратно вызвав unregister()."""
        names = [n for n in list(sys.modules.keys())
                 if n == addon_name or n.startswith(addon_name + ".")]

        for n in names:
            mod = sys.modules.get(n)
            if not mod:
                continue
            try:
                unregister = getattr(mod, "unregister", None)
                if callable(unregister):
                    unregister()
            except Exception:
                pass

        for n in names:
            sys.modules.pop(n, None)

    # ---- основной execute ----

    def execute(self, context):
        addon_item = get_addon_item(context, self.addon_index)
        if addon_item is None:
            self.report({'ERROR'}, "Неверный индекс аддона")
            return {'CANCELLED'}

        # Если в папке обнаружен другой аддон — сбросим флаг, reload пройдёт с новым именем
        if addon_item.identity_mismatch:
            addon_item.identity_mismatch = False

        source_dir = addon_item.path
        addon_name = addon_item.name

        ok, err = validate_addon_path(source_dir)
        if not ok:
            self.report({'ERROR'}, err)
            return {'CANCELLED'}

        # Автосохранение и очистка консоли
        settings = context.scene.dev_toolkit_settings
        if settings.autosave_on_reload and bpy.data.filepath:
            bpy.ops.wm.save_mainfile()
        if settings.clear_console:
            try:
                clear_python_console(context)
            except Exception:
                pass

        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        zip_path = os.path.join(tempfile.gettempdir(), f"{addon_name}_{timestamp}.zip")

        try:
            if not self.create_zip(source_dir, addon_name, zip_path):
                self.report({'ERROR'}, "ZIP-архив не был создан")
                return {'CANCELLED'}

            prev_name = addon_item.prev_name
            if prev_name and prev_name != addon_name:
                _blender_remove_addon(prev_name)
                self.clean_addon_modules(prev_name)
                addon_item.prev_name = ""

            if addon_name in context.preferences.addons:
                if not self.skip_unregister:
                    try:
                        bpy.ops.preferences.addon_disable(module=addon_name)
                    except Exception:
                        pass
                try:
                    bpy.ops.preferences.addon_remove(module=addon_name)
                except Exception:
                    pass
            self.clean_addon_modules(addon_name)

            # Установка и включение
            bpy.ops.preferences.addon_install(filepath=zip_path, overwrite=True)
            bpy.ops.preferences.addon_enable(module=addon_name)
            addon_item.is_enabled = True

        except Exception as e:
            addon_item.is_enabled = False
            self.report({'ERROR'}, f"Ошибка при перезагрузке аддона: {e}")
            return {'CANCELLED'}
        finally:
            try:
                if os.path.exists(zip_path):
                    os.remove(zip_path)
            except Exception:
                pass

        addon_item.last_reload = datetime.datetime.now().strftime("%H:%M:%S")
        addon_item.source_stamp = get_addon_source_stamp(source_dir)
        addon_item.source_identity = get_addon_identity(source_dir, addon_item.display_name or addon_name)
        addon_item.identity_mismatch = False
        self.report({'INFO'}, f"Аддон {addon_item.display_name or addon_name} перезагружен")
        force_full_ui_refresh()
        return {'FINISHED'}


class DEV_OT_ReloadSelectedAddons(Operator):
    """Перезагрузить все отмеченные аддоны."""
    bl_idname = "dev.reload_selected_addons"
    bl_label = "Обновить выбранные"
    bl_description = "Перезагрузить все аддоны, отмеченные флажком автообновления"
    bl_options = {'REGISTER', 'UNDO'}

    skip_unregister: BoolProperty(
        default=False,
        description="Пропустить отключение аддонов (если стандартная перезагрузка глючит).",
    )

    @classmethod
    def description(cls, context, properties):
        if properties.skip_unregister:
            return ("Перезагрузка без отключения: полезно, если unregister падает "
                    "или нужно сохранить состояние в памяти.")
        else:
            return ("Полная перезагрузка: отключить → установить из ZIP → включить. "
                    "Рекомендуемый способ.")

    def execute(self, context):
        reloaded = 0
        selected = 0
        for index, addon in enumerate(context.scene.dev_toolkit_addons):
            if addon.auto_reload:
                selected += 1
                result = bpy.ops.dev.reload_addon(
                    addon_index=index,
                    skip_unregister=self.skip_unregister,
                )
                if 'FINISHED' in result:
                    reloaded += 1

        if selected == 0:
            self.report({'WARNING'}, "Нет отмеченных аддонов: включите флажок автообновления в списке")
            return {'CANCELLED'}

        if reloaded < selected:
            self.report({'WARNING'}, f"Обновлено {reloaded} из {selected}. Проверьте сообщения об ошибках")
        else:
            self.report({'INFO'}, f"Обновлено аддонов: {reloaded}")
        return {'FINISHED'}


class DEV_OT_ChangeAddonName(Operator):
    """Изменить имя аддона."""
    bl_idname = "dev.change_addon_name"
    bl_label = "Изменить имя"
    bl_description = "Изменить отображаемое имя аддона в списке"
    bl_options = {'REGISTER', 'UNDO'}

    addon_index: IntProperty()
    new_name: StringProperty(name="Новое имя", description="Новое имя аддона", default="")

    def invoke(self, context, event):
        addon_item = get_addon_item(context, self.addon_index)
        if not addon_item:
            self.report({'ERROR'}, "Неверный индекс аддона")
            return {'CANCELLED'}
        self.new_name = addon_item.display_name or addon_item.name
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        addon_item = get_addon_item(context, self.addon_index)
        if not addon_item:
            self.report({'ERROR'}, "Неверный индекс аддона")
            return {'CANCELLED'}
        new_name = (self.new_name or "").strip()
        if not new_name:
            self.report({'ERROR'}, "Введите новое имя аддона")
            return {'CANCELLED'}
        # Проверка на коллизию имён
        for i, it in enumerate(context.scene.dev_toolkit_addons):
            if it.display_name == new_name and i != self.addon_index:
                self.report({'ERROR'}, f"Аддон с именем {new_name} уже существует")
                return {'CANCELLED'}
        addon_item.display_name = new_name
        self.report({'INFO'}, f"Отображаемое имя аддона изменено на {new_name}")
        force_full_ui_refresh()
        return {'FINISHED'}


class DEV_OT_AddonWarningInfo(Operator):
    """Показать подробности предупреждения (наведите мышь)."""
    bl_idname = "dev.addon_warning_info"
    bl_label = ""
    bl_options = {'INTERNAL'}

    message: StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        return props.message or ""

    def execute(self, context):
        return {'FINISHED'}


class DEV_OT_RefreshAddonList(Operator):
    """Обновить статусы аддонов в списке."""
    bl_idname = "dev.refresh_addon_list"
    bl_label = "Обновить список"
    bl_description = "Обновить отображаемые данные: статусы включения, имена из bl_info"
    bl_options = {'REGISTER'}

    def execute(self, context):
        source_changed = 0
        identity_conflicts = 0
        invalid_paths = 0
        for item in context.scene.dev_toolkit_addons:
            item.is_enabled = item.name in context.preferences.addons
            if item.path:
                ok, _ = validate_addon_path(item.path)
                if not ok:
                    invalid_paths += 1
                    continue
                bl_info = read_addon_bl_info(item.path)
                new_display = None
                if isinstance(bl_info, dict):
                    name_val = bl_info.get("name")
                    if isinstance(name_val, str) and name_val.strip():
                        new_display = name_val.strip()
                if new_display:
                    item.display_name = new_display
                new_stamp = get_addon_source_stamp(item.path)
                new_identity = get_addon_identity_from_info(bl_info, item.display_name or item.name)
                if new_stamp and new_stamp != item.source_stamp:
                    item.source_stamp = new_stamp
                    if item.source_identity and new_identity != item.source_identity:
                        # Другой аддон в той же папке — пересчитать имя модуля
                        settings = context.scene.dev_toolkit_settings
                        folder_module = ''.join(
                            c for c in os.path.basename(item.path) if (c.isalnum() or c == '_')
                        ) or "addon"
                        if settings.module_name_mode == 'BL_INFO':
                            new_base = sanitize_module_name(new_display, fallback=folder_module)
                        else:
                            new_base = sanitize_module_name(folder_module, fallback="addon")
                        new_module = make_unique_module_name(context, new_base)
                        if new_module != item.name:
                            item.prev_name = item.name
                            item.name = new_module
                        item.identity_mismatch = True
                        item.last_reload = f"Новый аддон: {new_display}. Нажмите Обновить"
                        identity_conflicts += 1
                    else:
                        item.identity_mismatch = False
                        item.last_reload = "Обнаружены изменения: нажмите Обновить"
                    item.source_identity = new_identity
                    source_changed += 1

        force_full_ui_refresh()
        if identity_conflicts:
            message = f"Новые аддоны обнаружены: {identity_conflicts}. Нажмите Обновить для установки"
            if invalid_paths:
                message += f", невалидных путей {invalid_paths}"
            self.report({'WARNING'}, message)
        elif source_changed or invalid_paths:
            message = f"Список обновлён: изменений в исходниках {source_changed}"
            if invalid_paths:
                message += f", невалидных путей {invalid_paths}"
            self.report({'WARNING'}, message)
        else:
            self.report({'INFO'}, "Список актуален, изменений не найдено")
        return {'FINISHED'}


# ------------------------- UI -------------------------

class DEV_UL_AddonsList(UIList):
    """Список аддонов для разработки."""

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            row = layout.row(align=True)
            row.prop(item, "auto_reload", text="")
            main_row = row.row()
            main_row.prop(item, "display_name", text="", emboss=False, icon='PLUGIN')
            edit_op = row.operator("dev.change_addon_name", text="", icon='GREASEPENCIL', emboss=False)
            edit_op.addon_index = index
            if item.identity_mismatch:
                main_row.label(text="", icon='CANCEL')
            elif item.prev_name:
                main_row.label(text="", icon='ERROR')
            elif item.is_enabled:
                main_row.label(text="", icon='CHECKMARK')
            remove_op = row.operator("dev.remove_addon", text="", icon='X', emboss=False)
            remove_op.addon_index = index
        elif self.layout_type in {'GRID'}:
            layout.alignment = 'CENTER'
            layout.label(text=item.display_name or item.name)


class DEV_PT_DevToolkitPanel(Panel):
    """Панель инструментов разработчика."""
    bl_label = "Developer Toolkit"
    bl_idname = "DEV_PT_DevToolkitPanel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Dev'

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        main_box = layout.box()

        row = main_box.row(align=True)
        row.operator("dev.add_addon", text="Добавить папку аддона", icon='ADD')
        row.separator(factor=0.3)
        row.operator("dev.refresh_addon_list", text="", icon='FILE_REFRESH')

        if len(scene.dev_toolkit_addons) > 0:
            hint_row = main_box.row(align=True)
            hint_row.label(text="Отметьте слева аддоны для массового обновления", icon='INFO')
            row = main_box.row()
            row.template_list(
                "DEV_UL_AddonsList", "",
                scene, "dev_toolkit_addons",
                scene, "dev_toolkit_addon_index",
                rows=3
            )
        else:
            empty_row = main_box.row()
            empty_row.label(text="Список пуст. Добавьте первый аддон кнопкой выше", icon='INFO')

        if 0 <= scene.dev_toolkit_addon_index < len(scene.dev_toolkit_addons):
            addon = scene.dev_toolkit_addons[scene.dev_toolkit_addon_index]
            info_box = main_box.box()

            status_row = info_box.row(align=True)
            status_row.label(text="Статус:", icon='PLUGIN')
            if addon.is_enabled:
                status_row.label(text="Включен", icon='CHECKMARK')
            else:
                status_row.label(text="Отключен", icon='PAUSE')

            path_row = info_box.row(align=True)
            path_row.label(text="Путь:", icon='FILE_FOLDER')
            path_row.label(text=addon.path or "(путь не задан)")

            time_row = info_box.row(align=True)
            time_row.label(text="Последнее обновление:", icon='TIME')
            if addon.identity_mismatch and addon.prev_name:
                time_row.alert = True
                time_row.label(text="Другой аддон в папке!", icon='ERROR')
                op = time_row.operator("dev.addon_warning_info", text="", icon='QUESTION', emboss=False)
                op.message = f"В папке обнаружен другой аддон: {addon.display_name} (вместо '{addon.prev_name}'). Нажмите Обновить для установки с новым именем."
            elif addon.identity_mismatch:
                time_row.alert = True
                time_row.label(text="Другой аддон в папке!", icon='ERROR')
                op = time_row.operator("dev.addon_warning_info", text="", icon='QUESTION', emboss=False)
                op.message = f"В папке обнаружен другой аддон: {addon.display_name}. Нажмите Обновить для установки."
            elif addon.prev_name:
                time_row.alert = True
                time_row.label(text="Имя модуля изменилось!", icon='ERROR')
                op = time_row.operator("dev.addon_warning_info", text="", icon='QUESTION', emboss=False)
                op.message = f"Имя модуля изменилось с '{addon.prev_name}'. Нажмите Обновить."
            elif addon.last_reload.startswith("Обнаружены изменения"):
                time_row.alert = True
                time_row.label(text=addon.last_reload, icon='ERROR')
            elif addon.last_reload and addon.last_reload != _NEVER_RELOADED:
                time_row.label(text=f"Обновлён в {addon.last_reload}")
            else:
                time_row.label(text="Еще не обновлялся", icon='ERROR')

        box = main_box.box()
        row = box.row(align=True)
        row.operator("dev.reload_selected_addons", text="Обновить", icon='FILE_REFRESH')
        op = row.operator("dev.reload_selected_addons", text="Обновить без отключения", icon='LOOP_BACK')
        op.skip_unregister = True

        settings_box = layout.box()
        row = settings_box.row()
        row.label(text="Настройки:", icon='PREFERENCES')
        row = settings_box.row(align=True)
        split = row.split(factor=0.5, align=True)
        split.prop(scene.dev_toolkit_settings, "autosave_on_reload")
        split.prop(scene.dev_toolkit_settings, "clear_console")
        row = settings_box.row()
        row.prop(scene.dev_toolkit_settings, "module_name_mode")
        hint_row = settings_box.row()
        if scene.dev_toolkit_settings.module_name_mode == 'BL_INFO':
            hint_row.label(text="Рекомендуется: имя берется из названия аддона и автоматически очищается.", icon='INFO')
        else:
            hint_row.label(text="Имя будет взято из папки. Используйте, если аддон требует фиксированное имя.", icon='INFO')


# ------------------------- РЕГИСТРАЦИЯ -------------------------

classes = [
    AddonDevToolkitSettings,
    AddonItem,
    DEV_OT_AddAddon,
    DEV_OT_RemoveAddon,
    DEV_OT_ReloadAddon,
    DEV_OT_ReloadSelectedAddons,
    DEV_OT_ChangeAddonName,
    DEV_OT_AddonWarningInfo,
    DEV_OT_RefreshAddonList,
    DEV_UL_AddonsList,
    DEV_PT_DevToolkitPanel,
]


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.dev_toolkit_settings = PointerProperty(type=AddonDevToolkitSettings)
    bpy.types.Scene.dev_toolkit_addons = CollectionProperty(type=AddonItem)
    bpy.types.Scene.dev_toolkit_addon_index = IntProperty(default=0)


def unregister():
    safe_delete_attr(bpy.types.Scene, "dev_toolkit_addon_index")
    safe_delete_attr(bpy.types.Scene, "dev_toolkit_addons")
    safe_delete_attr(bpy.types.Scene, "dev_toolkit_settings")
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
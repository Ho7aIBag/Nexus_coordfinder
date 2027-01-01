"""PySide6 desktop interface for NEXUS."""
from datetime import datetime
from io import BytesIO
import json
import hashlib
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import zipfile

from PIL import Image
from PySide6.QtCore import Qt, QThread, Signal, QTimer
from PySide6.QtGui import QPixmap, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFileDialog, QMessageBox, QPlainTextEdit, QProgressBar,
    QDialog, QFormLayout, QLineEdit, QSpinBox, QScrollArea, QToolButton, QComboBox, QMenu,
    QCheckBox, QGroupBox, QTabWidget,
)
import nexus_core as core
from nexus_credentials import Credentials

CONFIG = core.DATA_ROOT / 'nexus_config.json'
SESSION = core.DATA_ROOT / 'projects' / 'session'
CREDENTIALS = Credentials()
DEFAULTS = dict(gemini_api_key='', groq_api_key='', openrouter_api_key='',
    gemini_model='gemini-2.5-flash', groq_model='meta-llama/llama-4-scout-17b-16e-instruct',
    openrouter_model='google/gemini-2.5-flash', seed='',
    x_min=-100000, x_max=100000, y_min=-64, y_max=320, z_min=-100000, z_max=100000,
    threads=4, spawn_range=10000, gpu_tile=2048, scan_timeout=3600, backend='auto',
    provider_enabled={}, auto_analyze=True)

def load_config():
    try:
        raw = {**DEFAULTS, **json.loads(CONFIG.read_text(encoding='utf-8'))}
    except (OSError, ValueError, TypeError):
        raw = DEFAULTS.copy()
    result, migrated = CREDENTIALS.load(raw)
    if migrated:
        try:
            _write_config(CREDENTIALS.public_config(raw))
        except OSError:
            CREDENTIALS.notice = ('Keys were copied to the OS vault, but the legacy config '
                                  'could not be cleaned. Check file permissions.')
    return result


def _write_config(cfg):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='nexus-', suffix='.tmp', dir=CONFIG.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(cfg, stream, indent=2)
        temporary.replace(CONFIG)
    finally:
        temporary.unlink(missing_ok=True)


def save_config(cfg):
    _write_config(CREDENTIALS.save(cfg))


def save_session_image(data):
    """Keep each screenshot locally and atomically update the last-image pointer."""
    digest = hashlib.sha256(data).hexdigest()
    images = SESSION / 'screenshots'
    images.mkdir(parents=True, exist_ok=True)
    target = images / (digest + '.png')
    if not target.exists():
        temporary = target.with_suffix('.tmp')
        temporary.write_bytes(data)
        temporary.replace(target)
    pointer = SESSION / 'last_image.json'
    temporary = pointer.with_suffix('.tmp')
    temporary.write_text(json.dumps({'sha256': digest}), encoding='utf-8')
    temporary.replace(pointer)


def load_session_image():
    try:
        digest = json.loads((SESSION / 'last_image.json').read_text(encoding='utf-8'))['sha256']
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            return None
        data = (SESSION / 'screenshots' / (digest + '.png')).read_bytes()
        return data if hashlib.sha256(data).hexdigest() == digest else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def provider_enabled(cfg, name):
    enabled = cfg.get('provider_enabled', {})
    return enabled.get(name, True) is True if isinstance(enabled, dict) else True


class AutoSaveDialog(QDialog):
    def setup_autosave(self, cfg, parent, signals):
        self.cfg = dict(cfg)
        self.owner = parent
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(700)
        self.save_timer.timeout.connect(lambda: self.save_changes(False))
        for signal in signals:
            signal.connect(lambda *_: self.save_timer.start())

    def save_changes(self, show_error):
        self.save_timer.stop()
        try:
            result = self.snapshot()
        except (ValueError, KeyError) as exc:
            if show_error:
                QMessageBox.warning(self, 'Settings', str(exc))
            return False
        if result != self.cfg:
            if self.owner is not None:
                if not self.owner.persist(result):
                    return False
            else:
                save_config(result)
            self.cfg = result
        return True

    def accept(self):
        if self.save_changes(True):
            super().accept()

    def reject(self):
        self.save_changes(False)
        super().reject()


class ProviderDialog(AutoSaveDialog):
    def __init__(self, cfg, selected=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle('AI vision providers')
        self.resize(550, 330)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('Enabled providers with API keys receive the screenshot for analysis.'))
        self.tabs = QTabWidget()
        self.fields = {}
        for name in core.PROVIDERS:
            page = QWidget()
            form = QFormLayout(page)
            enabled = QCheckBox('Enable ' + name)
            enabled.setChecked(provider_enabled(cfg, name))
            key = QLineEdit(str(cfg.get(name.lower() + '_api_key', '')))
            key.setEchoMode(QLineEdit.Password)
            key.setPlaceholderText('Enter API key')
            model = QLineEdit(str(cfg.get(name.lower() + '_model', '')))
            show = QCheckBox('Show API key')
            show.toggled.connect(lambda checked, field=key: field.setEchoMode(
                QLineEdit.Normal if checked else QLineEdit.Password))
            form.addRow(enabled)
            form.addRow('API key', key)
            form.addRow('Vision model ID', model)
            form.addRow(show)
            self.fields[name] = (enabled, key, model)
            self.tabs.addTab(page, name)
        if selected in core.PROVIDERS:
            self.tabs.setCurrentIndex(core.PROVIDERS.index(selected))
        layout.addWidget(self.tabs)
        self.storage_status = QLabel(CREDENTIALS.notice or 'Keys are stored in the OS credential manager.')
        self.storage_status.setWordWrap(True)
        layout.addWidget(self.storage_status)
        save = QPushButton('Done · changes save automatically')
        save.clicked.connect(self.accept)
        layout.addWidget(save)
        signals = [signal for toggle, key, model in self.fields.values()
                   for signal in (toggle.toggled, key.textChanged, model.textChanged)]
        self.setup_autosave(cfg, parent, signals)

    def save_changes(self, show_error):
        saved = super().save_changes(show_error)
        self.storage_status.setText(CREDENTIALS.notice or 'Keys are stored in the OS credential manager.')
        return saved

    def snapshot(self):
        result = dict(self.cfg)
        enabled = {}
        for name, (toggle, key, model) in self.fields.items():
            enabled[name] = toggle.isChecked()
            if toggle.isChecked() and key.text().strip() and not model.text().strip():
                raise ValueError(name + ' needs a vision model ID.')
            result[name.lower() + '_api_key'] = key.text().strip()
            result[name.lower() + '_model'] = model.text().strip()
        result['provider_enabled'] = enabled
        return result

def import_textures(jar):
    """Import only named block textures from a user-selected local client jar."""
    target = core.REFERENCES
    target.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    count = 0
    with zipfile.ZipFile(jar) as archive:
        for name in sorted(set(core.TOP_TEXTURES.values()) | set(core.SIDE_TEXTURES.values())):
            member = 'assets/minecraft/textures/block/' + name + '.png'
            try:
                info = archive.getinfo(member)
            except KeyError:
                continue
            if info.file_size > 2_000_000:
                continue
            data = archive.read(info)
            with Image.open(BytesIO(data)) as im:
                if im.format != 'PNG' or im.size != (16, 16):
                    continue
                im.verify()
            dest = target / (name + '.png')
            if dest.exists() and dest.read_bytes() == data:
                count += 1
                continue
            if dest.exists():
                shutil.copy2(dest, dest.with_name(dest.name + '.' + stamp + '.bak'))
            dest.write_bytes(data)
            count += 1
    if count:
        manifest = target / 'source.json'
        if manifest.exists():
            shutil.copy2(manifest, manifest.with_name(manifest.name + '.' + stamp + '.bak'))
        manifest.write_text(json.dumps({'client_jar': Path(jar).name, 'imported': stamp,
                                        'count': count}, indent=2), encoding='utf-8')
    return count

class Settings(AutoSaveDialog):
    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setWindowTitle('NEXUS settings')
        self.resize(520, 650)
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        form = QFormLayout(body)
        self.fields = {}
        for key in ('seed', 'x_min', 'x_max', 'y_min', 'y_max', 'z_min', 'z_max'):
            field = QLineEdit(str(cfg[key]))
            self.fields[key] = field
            form.addRow(key.replace('_', ' ').upper(), field)
        for key, low, high in (('threads', 1, 256), ('spawn_range', 256, 30000000),
                               ('gpu_tile', 16, 8192), ('scan_timeout', 30, 86400)):
            field = QSpinBox()
            field.setRange(low, high)
            field.setValue(int(cfg[key]))
            self.fields[key] = field
            form.addRow(key.replace('_', ' ').title(), field)
        backend = QComboBox()
        backend.addItems(['auto', 'gpu', 'cpu'])
        backend.setCurrentText(cfg.get('backend', 'auto'))
        self.fields['backend'] = backend
        form.addRow('CoordsFinder backend', backend)
        scroll.setWidget(body)
        outer.addWidget(scroll)
        outer.addWidget(QLabel('Auto tries GPU first and reports any CPU retry. Offset searches require CPU.'))
        save = QPushButton('Done · changes save automatically')
        save.clicked.connect(self.accept)
        outer.addWidget(save)
        signals = [field.valueChanged if isinstance(field, QSpinBox) else
                   field.currentTextChanged if isinstance(field, QComboBox) else field.textChanged
                   for field in self.fields.values()]
        self.setup_autosave(cfg, parent, signals)

    def snapshot(self):
        result = dict(self.cfg)
        for key, field in self.fields.items():
            value = (field.value() if isinstance(field, QSpinBox) else
                     field.currentText() if isinstance(field, QComboBox) else field.text().strip())
            if key in ('x_min', 'x_max', 'y_min', 'y_max', 'z_min', 'z_max'):
                value = int(value)
            result[key] = value
        seed = int(result['seed']) if result['seed'] else None
        if seed is not None and not -(1 << 63) <= seed < (1 << 63):
            raise ValueError('Seed must be a signed 64-bit integer')
        for axis in 'xyz':
            if result[axis+'_min'] >= result[axis+'_max']:
                raise ValueError('Each minimum must be below its maximum')
        core.make_config({'textures': [dict(x=0, y=0, z=0, variant=0)]}, result)
        return result

class Worker(QThread):
    progress = Signal(str)
    completed = Signal(object)
    failed = Signal(str)
    def __init__(self, image, cfg):
        super().__init__()
        self.image, self.cfg = image, cfg
    def run(self):
        try:
            self.completed.emit(core.analyze(self.image, self.cfg, self.progress.emit))
        except Exception as exc:
            self.failed.emit(str(exc))

class Nexus(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg, self.image, self.pix, self.worker = load_config(), None, None, None
        self.last_origin = None
        self.setWindowTitle('NEXUS | Coordinate Finder')
        self.resize(1080, 780)
        self.setMinimumSize(850, 650)
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(16, 10, 16, 10)
        outer.setSpacing(8)
        title = QLabel('NEXUS  /  Coordinate Finder')
        title.setObjectName('title')
        outer.addWidget(title)
        toolbar = QHBoxLayout()
        self.run_btn = QPushButton('START ANALYSIS')
        self.run_btn.setObjectName('primary')
        self.run_btn.clicked.connect(self.start)
        toolbar.addWidget(self.run_btn)
        self.configure_btn = QPushButton('Configure AI providers')
        self.configure_btn.clicked.connect(lambda: self.configure_providers())
        toolbar.addWidget(self.configure_btn)
        self.upload_btn = QPushButton('Upload image')
        self.upload_btn.clicked.connect(self.upload)
        self.paste_btn = QPushButton('Paste image')
        self.paste_btn.clicked.connect(self.paste)
        self.settings_btn = QPushButton('Settings')
        self.settings_btn.clicked.connect(self.settings)
        for button in (self.upload_btn, self.paste_btn, self.settings_btn):
            toolbar.addWidget(button)
        toolbar.addStretch()
        outer.addLayout(toolbar)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        self.subtitle = QLabel()
        layout.addWidget(self.subtitle)
        actions = QHBoxLayout()
        self.refs_btn = QPushButton('Import vanilla textures')
        self.refs_btn.clicked.connect(self.references)
        actions.addWidget(self.refs_btn)
        self.cal_btn = QToolButton()
        self.cal_btn.setText('Calibration')
        self.cal_btn.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.cal_btn)
        menu.addAction('Load calibration JSON', self.load_calibration)
        menu.addAction('Export calibration template', self.export_calibration)
        menu.addAction('Clear calibration', self.clear_calibration)
        self.cal_btn.setMenu(menu)
        actions.addWidget(self.cal_btn)
        actions.addStretch()
        layout.addLayout(actions)
        providers = QGroupBox('AI vision providers')
        provider_layout = QHBoxLayout(providers)
        self.provider_widgets = {}
        for name in core.PROVIDERS:
            column = QVBoxLayout()
            toggle = QCheckBox(name)
            status = QLabel()
            status.setWordWrap(True)
            configure = QPushButton('Configure ' + name)
            configure.clicked.connect(lambda checked=False, n=name: self.configure_providers(n))
            toggle.toggled.connect(lambda checked, n=name: self.toggle_provider(n, checked))
            column.addWidget(toggle)
            column.addWidget(status)
            column.addWidget(configure)
            provider_layout.addLayout(column, 1)
            self.provider_widgets[name] = (toggle, status, configure)
        layout.addWidget(providers)
        engines = QGroupBox('Automatic engine workflow')
        engine_layout = QHBoxLayout(engines)
        self.engine_states = {}
        for name, description in (
                ('CoordsFinder', 'Block analysis and candidate search'),
                ('CloudFinder', 'Cloud pattern coordinate evidence'),
                ('SeedMapper', 'Seed, biome and structure evidence')):
            label = QLabel(name + '\n' + description + '\nReady')
            label.setWordWrap(True)
            engine_layout.addWidget(label, 1)
            self.engine_states[name] = (label, description)
        layout.addWidget(engines)
        self.auto_analyze = QCheckBox('Analyze automatically after upload or paste')
        self.auto_analyze.setChecked(bool(self.cfg.get('auto_analyze', True)))
        self.auto_analyze.toggled.connect(self.toggle_auto)
        layout.addWidget(self.auto_analyze)
        content = QHBoxLayout()
        left, right = QVBoxLayout(), QVBoxLayout()
        self.preview = QLabel('Upload or paste a Minecraft screenshot')
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(340, 220)
        self.preview.setObjectName('preview')
        left.addWidget(self.preview, 1)
        content.addLayout(left, 4)
        self.coordinate = QLabel('No candidate yet')
        self.coordinate.setObjectName('coordinate')
        self.coordinate.setWordWrap(True)
        right.addWidget(self.coordinate)
        self.verification = QLabel('Verification status will appear here.')
        self.verification.setWordWrap(True)
        right.addWidget(self.verification)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        right.addWidget(self.summary)
        self.status = QLabel('Ready')
        self.status.setWordWrap(True)
        right.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        right.addWidget(self.progress)
        self.count = QLabel('Validated block observations  ·  0')
        right.addWidget(self.count)
        self.evidence_btn = QToolButton()
        self.evidence_btn.setText('Evidence and verification')
        self.evidence_btn.setCheckable(True)
        self.evidence = QPlainTextEdit()
        self.evidence.setReadOnly(True)
        self.evidence.hide()
        self.evidence_btn.toggled.connect(self.evidence.setVisible)
        right.addWidget(self.evidence_btn)
        right.addWidget(self.evidence, 1)
        content.addLayout(right, 5)
        layout.addLayout(content, 3)
        log_btn = QToolButton()
        log_btn.setText('Diagnostic log')
        log_btn.setCheckable(True)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1500)
        self.log.setMaximumHeight(170)
        self.log.hide()
        log_btn.toggled.connect(self.log.setVisible)
        layout.addWidget(log_btn)
        layout.addWidget(self.log)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        self.setCentralWidget(central)
        self.paste_shortcut = QShortcut(QKeySequence.Paste, self)
        self.paste_shortcut.activated.connect(self.paste)
        self.setStyleSheet('''
            QMainWindow, QWidget { background:#151923; color:#e5eaf3; font-size:14px; }
            QLabel#title { font-size:28px; font-weight:700; color:#f5f7ff; }
            QLabel#preview, QLabel#coordinate { background:#202737; border:1px solid #344158;
                border-radius:12px; padding:14px; }
            QLabel#coordinate { font-size:25px; font-weight:700; color:#91c9ff; }
            QPushButton, QToolButton { background:#283449; border:1px solid #3b4b64;
                border-radius:7px; padding:9px 13px; }
            QPushButton:hover, QToolButton:hover { background:#354963; }
            QPushButton#primary { background:#2866b5; font-weight:700; padding:13px; }
            QPushButton:disabled { background:#29303d; color:#8190a2; }
            QLineEdit, QSpinBox, QPlainTextEdit { background:#202737; border:1px solid #344158;
                border-radius:5px; padding:6px; selection-background-color:#2866b5; }
            QProgressBar { background:#202737; border:1px solid #344158; border-radius:5px;
                text-align:center; min-height:18px; }
            QProgressBar::chunk { background:#397ac7; border-radius:4px; }
        ''')
        self.refresh()
        saved_image = load_session_image()
        if saved_image:
            try:
                with Image.open(BytesIO(saved_image)) as image:
                    self.set_image(image, restore=True)
            except (OSError, ValueError):
                self.status.setText('Saved screenshot could not be restored.')
        if CREDENTIALS.notice:
            self.status.setText(CREDENTIALS.notice)

    def refresh(self):
        refs = sum((core.REFERENCES / (n + '.png')).is_file()
                   for n in set(core.TOP_TEXTURES.values()) | set(core.SIDE_TEXTURES.values()))
        configured = ', '.join(core.configured_providers(self.cfg)) or 'none'
        cal = 'loaded' if self.cfg.get('calibration') else 'none'
        self.subtitle.setText(f"Java 26.4  ·  {self.cfg['backend'].upper()}  ·  Providers: {configured}  ·  References: {refs}  ·  Calibration: {cal}")
        for name, (toggle, status, _) in self.provider_widgets.items():
            enabled = provider_enabled(self.cfg, name)
            toggle.blockSignals(True)
            toggle.setChecked(enabled)
            toggle.blockSignals(False)
            key = bool(str(self.cfg.get(name.lower() + '_api_key', '')).strip())
            model = self.cfg.get(name.lower() + '_model', '')
            state = 'Disabled' if not enabled else 'Configured' if key and model else 'Needs key or model'
            status.setText(f'{state} · {model or "No model"}')

    def persist(self, cfg):
        try:
            save_config(cfg)
            self.cfg = cfg
            self.refresh()
            if CREDENTIALS.notice:
                self.status.setText(CREDENTIALS.notice)
            return True
        except OSError as exc:
            QMessageBox.warning(self, 'Settings', str(exc))
            self.refresh()
            return False

    def configure_providers(self, selected=None):
        dialog = ProviderDialog(self.cfg, selected, self)
        dialog.exec()

    def toggle_provider(self, name, checked):
        enabled = {n: provider_enabled(self.cfg, n) for n in core.PROVIDERS}
        enabled[name] = checked
        self.persist(dict(self.cfg, provider_enabled=enabled))

    def toggle_auto(self, checked):
        if not self.persist(dict(self.cfg, auto_analyze=checked)):
            self.auto_analyze.blockSignals(True)
            self.auto_analyze.setChecked(bool(self.cfg.get('auto_analyze', True)))
            self.auto_analyze.blockSignals(False)

    def settings(self):
        dialog = Settings(self.cfg, self)
        dialog.exec()

    def references(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Select your local vanilla client JAR', '',
                                               'Minecraft client JAR (*.jar)')
        if path:
            try:
                count = import_textures(path)
                QMessageBox.information(self, 'Texture references',
                    f'Imported {count} 16×16 textures. Ensure the JAR matches your screenshot version.')
                self.refresh()
            except Exception as exc:
                QMessageBox.warning(self, 'Texture import', str(exc))

    def load_calibration(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Load measured calibration', '', 'JSON (*.json)')
        if path:
            try:
                data = json.loads(Path(path).read_text(encoding='utf-8'))
                if not isinstance(data, dict) or not data.get('source') or not data.get('image_sha256'):
                    raise ValueError('Calibration needs source and image_sha256')
                self.persist(dict(self.cfg, calibration=data))
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, 'Calibration', str(exc))

    def export_calibration(self):
        if not self.image:
            QMessageBox.information(self, 'Calibration', 'Load a screenshot first.')
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Export calibration template', 'calibration.json', 'JSON (*.json)')
        if path:
            data = dict(source='', image_sha256=hashlib.sha256(self.image).hexdigest(),
                        origin_corners=self.last_origin, offsets=[],
                        cloud_alignment={'source': '', 'world_z_offsets': {}, 'fast': False})
            try:
                Path(path).write_text(json.dumps(data, indent=2), encoding='utf-8')
            except OSError as exc:
                QMessageBox.warning(self, 'Calibration', str(exc))

    def clear_calibration(self):
        cfg = dict(self.cfg)
        cfg.pop('calibration', None)
        self.persist(cfg)

    def set_image(self, image, restore=False):
        try:
            image = image.convert('RGB')
            data = BytesIO()
            image.save(data, 'PNG')
            pix = QPixmap()
            if not pix.loadFromData(data.getvalue()):
                raise ValueError('Cannot decode image')
            self.image, self.pix = data.getvalue(), pix
            self.last_origin = None
            calibration = self.cfg.get('calibration')
            if calibration and calibration.get('image_sha256') != hashlib.sha256(self.image).hexdigest():
                cfg = dict(self.cfg)
                cfg.pop('calibration', None)
                self.persist(cfg)
            self.fit()
            saved = True
            if not restore:
                try:
                    save_session_image(self.image)
                except OSError as exc:
                    saved = False
                    QMessageBox.warning(self, 'Screenshot autosave', str(exc))
            state = 'restored' if restore else 'saved' if saved else 'not saved'
            self.status.setText(f'Screenshot {state}  ·  {image.width} × {image.height}')
            if not restore and self.auto_analyze.isChecked():
                if core.configured_providers(self.cfg):
                    QTimer.singleShot(0, self.start)
                else:
                    self.status.setText('Screenshot loaded. Configure an AI vision provider to analyze it.')
        except Exception as exc:
            QMessageBox.warning(self, 'Image', str(exc))

    def fit(self):
        if self.pix:
            self.preview.setPixmap(self.pix.scaled(self.preview.contentsRect().size(),
                Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'preview'):
            self.fit()

    def upload(self, start_after=False):
        path, _ = QFileDialog.getOpenFileName(self, 'Screenshot', '',
                                               'Images (*.png *.jpg *.jpeg *.webp)')
        if path:
            try:
                with Image.open(path) as im:
                    self.set_image(im)
                if start_after and not self.auto_analyze.isChecked() and self.image:
                    QTimer.singleShot(0, self.start)
            except Exception as exc:
                QMessageBox.warning(self, 'Image', str(exc))

    def paste(self):
        img = QApplication.clipboard().image()
        if img.isNull():
            QMessageBox.information(self, 'Clipboard', 'Clipboard has no image.')
            return
        data = BytesIO()
        img.save(data, 'PNG')
        data.seek(0)
        with Image.open(data) as im:
            self.set_image(im)

    def busy(self, value):
        for button in (self.run_btn, self.configure_btn, self.settings_btn, self.refs_btn, self.cal_btn,
                       self.upload_btn, self.paste_btn):
            button.setEnabled(not value)
        for toggle, _, configure in self.provider_widgets.values():
            toggle.setEnabled(not value)
            configure.setEnabled(not value)
        self.auto_analyze.setEnabled(not value)
        self.paste_shortcut.setEnabled(not value)

    def engine_state(self, name, state):
        label, description = self.engine_states[name]
        label.setText(name + '\n' + description + '\n' + state)

    def start(self):
        if self.worker and self.worker.isRunning():
            return
        if not self.image:
            self.upload(start_after=True)
            return
        if not core.configured_providers(self.cfg):
            self.configure_providers()
            if core.configured_providers(self.cfg):
                QTimer.singleShot(0, self.start)
            return
        self.busy(True)
        self.refresh()
        self.log.clear()
        self.evidence.clear()
        self.coordinate.setText('Analysis in progress')
        self.verification.setText('Waiting for engine evidence.')
        self.summary.clear()
        for name in self.engine_states:
            self.engine_state(name, 'Queued')
        self.progress.setRange(0, 0)
        self.worker = Worker(self.image, dict(self.cfg))
        self.worker.progress.connect(self.update_status)
        self.worker.completed.connect(self.complete)
        self.worker.failed.connect(self.failure)
        self.worker.finished.connect(lambda: self.busy(False))
        self.worker.start()

    def update_status(self, message):
        self.status.setText(message)
        self.log.appendPlainText(message)
        for name, (_, status, _) in self.provider_widgets.items():
            prefix = 'Vision ' + name + ': '
            if message.startswith(prefix):
                status.setText(message[len(prefix):].capitalize() + ' · ' + self.cfg[name.lower() + '_model'])
        for name in self.engine_states:
            prefix = 'Engine ' + name + ': '
            if message.startswith(prefix):
                self.engine_state(name, message[len(prefix):].capitalize())
        if message.startswith('Validated '):
            self.count.setText(message)
        match = re.search(r'Progress: (\d+)/(\d+) work items', message)
        if match and int(match[2]):
            self.progress.setRange(0, 100)
            self.progress.setValue(min(100, int(match[1])*100//int(match[2])))

    def complete(self, report):
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        candidates = report['candidates']
        self.last_origin = (None if report.get('source_view') else
                            report['evidence'].get('origin_corners'))
        for name in self.engine_states:
            result = report[name.lower()]
            self.engine_state(name, result.get('status', 'Finished'))
        if candidates:
            r = candidates[0]
            y = r['y'] if r['y'] is not None else 'UNKNOWN'
            self.coordinate.setText(f"X {r['x']}   Y {y}   Z {r['z']}")
            self.summary.setText(f"Direction {r['direction']}°  ·  Mismatches {r['mismatches']}\n"
                f"Biome agreements {r.get('biome_agreements', 0)}  ·  "
                f"Cloud {('Z aligned' if r.get('cloud_support') is True else 'Z conflict' if r.get('cloud_support') is False else 'direction aligned' if r.get('cloud_direction_support') is True else 'uncompared')}  ·  "
                f"Structure context {r.get('structure_support', 0)}")
        else:
            self.coordinate.setText('No supported coordinate')
            notes = report.get('notes', [])
            self.summary.setText(notes[-1] if notes else
                'No engine candidate passed the available evidence checks. See the report for details.')
            leads = report.get('seedmapper', {}).get('leads', [])
            if leads:
                first = leads[0]
                self.summary.setText(f"{len(leads)} approximate biome-boundary leads. "
                    f"First area near X {first['x']}, Z {first['z']} "
                    f"({', '.join(first['biomes'])}). See Evidence for the search limits.")
        self.verification.setText(report['verification'])
        self.count.setText('Validated block observations  ·  ' + str(len(report['evidence']['textures'])) +
                           '  ·  Measured offsets  ·  ' + str(len(report['evidence'].get('offsets', []))))
        self.status.setText('Analysis finished')
        cf = report['coordsfinder']
        details = {'verification': report['verification'], 'equally_ranked': report['top_tied'],
            'tied_candidate_examples': candidates[:min(report['top_tied'], 10)] if report['top_tied'] > 1 else [],
            'notes': report.get('notes', []),
            'best_candidate': candidates[0] if candidates else None,
            'validated_evidence': report['evidence'], 'coordsfinder': {k:v for k,v in cf.items() if k != 'matches'},
            'cloudfinder': {k:v for k,v in report['cloudfinder'].items() if k != 'matches'},
            'seedmapper_status': report['seedmapper']['status'], 'provider_errors': report['provider_errors'],
            'seedmapper_biome_search': {k:v for k,v in report['seedmapper'].items()
                if k not in ('results', 'status')},
            'vision_diagnostics': report.get('vision_diagnostics', {}),
            'report_directory': report['run_directory']}
        self.evidence.setPlainText(json.dumps(details, indent=2))
        self.log.appendPlainText('Report: ' + report['run_directory'])
        if cf.get('detail'):
            self.log.appendPlainText(cf['detail'])

    def failure(self, message):
        for name in self.engine_states:
            self.engine_state(name, 'Analysis stopped')
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.coordinate.setText('Analysis failed')
        self.status.setText(message)
        self.log.appendPlainText(message)

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            event.ignore()
            QMessageBox.information(self, 'NEXUS', 'Wait for the active analysis to finish.')
        else:
            event.accept()

def main():
    app = QApplication(sys.argv)
    window = Nexus()
    window.show()
    return app.exec()

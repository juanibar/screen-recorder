import sys
import os
import re
import shutil
import tempfile
import subprocess
import platform
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict

from PyQt6.QtWidgets import (
    QApplication, QWidget, QPushButton, QVBoxLayout, QHBoxLayout,
    QLabel, QCheckBox, QComboBox, QFileDialog, QMessageBox, QGroupBox, QPlainTextEdit
)
from PyQt6.QtCore import Qt, QTimer

# ================== Plataforma ==================
IS_WIN = platform.system().lower().startswith("win")
IS_MAC = platform.system().lower().startswith("darwin")
IS_LINUX = platform.system().lower().startswith("linux")

# ================== FFmpeg local ==================
SCRIPT_DIR = Path(__file__).resolve().parent

def resolve_ffmpeg() -> str:
    """
    Busca ffmpeg ejecutable:
    1) ./ffmpeg.exe
    2) ./ffmpeg/ffmpeg.exe
    3) ./bin/ffmpeg.exe
    4) ./ffmpeg (Linux/Mac)
    5) ./ffmpeg/ffmpeg
    6) PATH
    """
    candidates = [
        SCRIPT_DIR / "ffmpeg.exe",
        SCRIPT_DIR / "ffmpeg" / "ffmpeg.exe",
        SCRIPT_DIR / "bin" / "ffmpeg.exe",
        SCRIPT_DIR / "ffmpeg",
        SCRIPT_DIR / "ffmpeg" / "ffmpeg",
        "ffmpeg",
    ]
    for c in candidates:
        if isinstance(c, str):
            # si es string, probamos which o dejar que lo resuelva el SO
            from shutil import which
            if which(c):
                return c
        else:
            if c.exists():
                return str(c)
    return "ffmpeg"

FFMPEG_BIN = resolve_ffmpeg()

def ffmpeg_cmd(*args: str) -> list:
    return [FFMPEG_BIN] + list(args)

# ================== Utils ==================
def have_ffmpeg() -> bool:
    try:
        subprocess.run(ffmpeg_cmd("-version"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return True
    except Exception:
        return False

def run_and_capture(cmd_list):
    try:
        p = subprocess.run(cmd_list, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
        return p.returncode, p.stdout
    except Exception as e:
        return -1, str(e)

def timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")

def ffmpeg_devices_text():
    rc, out = run_and_capture(ffmpeg_cmd("-hide_banner", "-devices"))
    return out.strip()

# Antes: def quote_device(s: str) -> str: ...
def quote_device(s: str) -> str:
    # En dshow con subprocess NO se deben usar comillas.
    # También limpiamos comillas si vinieran del userData.
    return (s or "").strip().strip('"')

# ================== Listado de dispositivos ==================
def list_dshow_audio_devices_detail() -> List[Dict[str, str]]:
    """
    Devuelve [{"friendly": "...", "alt": "@device_..."}] para audio en Windows.
    Parsea bien aunque las líneas tengan prefijo "[dshow @ ...]".
    """
    rc, out = run_and_capture(ffmpeg_cmd("-hide_banner", "-f", "dshow", "-list_devices", "true", "-i", "dummy"))
    devices = []
    in_audio = False
    last_idx = None

    for raw in out.splitlines():
        line = raw.strip()
        if "DirectShow audio devices" in line:
            in_audio = True
            last_idx = None
            continue
        if "DirectShow video devices" in line:
            in_audio = False
            last_idx = None
            continue

        if in_audio:
            # ... "Microphone (...)" (audio)
            m_friendly = re.search(r'"([^"]+)"\s+\(audio\)', line)  # <-- no anclado al inicio
            if m_friendly:
                devices.append({"friendly": m_friendly.group(1), "alt": ""})
                last_idx = len(devices) - 1
                continue

            # ... Alternative name "@device_..."
            m_alt = re.search(r'Alternative name\s+"([^"]+)"', line)
            if m_alt and last_idx is not None:
                devices[last_idx]["alt"] = m_alt.group(1)

    # Fallback si algo falló con el bloque:
    if not devices:
        last_idx = None
        for raw in out.splitlines():
            line = raw.strip()
            m_friendly = re.search(r'"([^"]+)"\s+\(audio\)', line)
            if m_friendly:
                devices.append({"friendly": m_friendly.group(1), "alt": ""})
                last_idx = len(devices) - 1
                continue
            m_alt = re.search(r'Alternative name\s+"([^"]+)"', line)
            if m_alt and last_idx is not None:
                devices[last_idx]["alt"] = m_alt.group(1)

    # Dedup por 'friendly' y ordenar
    seen = set()
    result = []
    for d in devices:
        if d["friendly"] not in seen:
            seen.add(d["friendly"])
            result.append(d)

    def score(d):
        n = d["friendly"].lower()
        if "stereo mix" in n or "virtual-audio-capturer" in n or "vb-audio" in n:
            return (0, n)
        if "microphone" in n or "micrófono" in n or " mic" in n:
            return (1, n)
        return (2, n)
    result.sort(key=score)
    return result


def split_windows_audio_devices():
    """
    Separa dispositivos DirectShow en:
      - sys_devs: loopback/sistema (Stereo Mix, virtual-audio-capturer, VB-Cable, What U Hear, etc.)
      - mic_devs: micrófonos/entradas (Microphone, Mic, Line In, etc.)
    """
    detail = list_dshow_audio_devices_detail()
    sys_keywords = [
        "stereo mix", "mezcla estéreo", "mixagem estéreo",
        "virtual-audio-capturer", "vb-audio", "cable output",
        "what u hear", "wave out", "rec playback", "speaker loopback"
    ]
    mic_keywords = [
        "microphone", "micrófono", " mic", "line in", "entrada de línea"
    ]

    sys_devs, mic_devs = [], []
    for d in detail:
        name = d["friendly"].lower()
        is_sys = any(k in name for k in sys_keywords)
        is_mic = any(k in name for k in mic_keywords)

        if is_sys and not is_mic:
            sys_devs.append(d)
        elif is_mic and not is_sys:
            mic_devs.append(d)
        else:
            # Si no podemos clasificar, lo tratamos como mic/entrada
            mic_devs.append(d)

    return sys_devs, mic_devs


def list_audio_inputs_macos():
    rc, out = run_and_capture(ffmpeg_cmd("-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", '""'))
    devices = []
    in_audio = False
    for line in out.splitlines():
        if "AVFoundation audio devices:" in line:
            in_audio = True
            continue
        if "AVFoundation video devices:" in line:
            in_audio = False
            continue
        if in_audio:
            m = re.search(r'\[(\d+)\]\s+(.*)$', line.strip())
            if m:
                idx = m.group(1).strip()
                name = m.group(2).strip()
                devices.append(f"{idx}:{name}")
    return devices

# ================== Grabador ==================
class Recorder:
    """
    Maneja ffmpeg en segmentos. Pausar = cerrar segmento; Reanudar = abrir otro;
    Detener = concatena y guarda un único MP4.
    """
    def __init__(self, fps=30, preset="veryfast", crf=22):
        self.fps = int(fps)
        self.preset = preset
        self.crf = int(crf)
        self.tmpdir = Path(tempfile.mkdtemp(prefix="screenrec_"))
        self.segments = []
        self.proc: Optional[subprocess.Popen] = None
        self.segment_idx = 0
        self.recording = False
        self.log_fh: Optional[object] = None
        self.log_path = self.tmpdir / "ffmpeg_last.log"

        self.record_system_audio = False
        self.record_microphone = False
        self.system_device: Optional[str] = None  # alt si existe; si no, friendly
        self.mic_device: Optional[str] = None

    def _build_video_input(self):
        if IS_WIN:
            return ["-f", "gdigrab", "-framerate", str(self.fps), "-draw_mouse", "1", "-i", "desktop"]
        elif IS_MAC:
            return ["-f", "avfoundation", "-framerate", str(self.fps), "-capture_cursor", "1", "-i", "1:"]
        else:
            disp = os.environ.get("DISPLAY", ":0.0")
            return ["-f", "x11grab", "-framerate", str(self.fps), "-draw_mouse", "1", "-i", disp]

    def _build_audio_inputs(self):
        inputs = []
        maps = None

        if IS_WIN:
            idx = 1  # 0 es video
            mic_map = None
            sys_map = None

            if self.record_microphone and self.mic_device:
                dev = quote_device(self.mic_device)  # sin comillas
                # dshow: pasar audio=<device> tal cual, una sola -i por input
                inputs += ["-f", "dshow", "-rtbufsize", "256M", "-i", f"audio={dev}"]
                mic_map = f"{idx}:a"
                idx += 1

            if self.record_system_audio and self.system_device:
                dev = quote_device(self.system_device)  # sin comillas
                inputs += ["-f", "dshow", "-rtbufsize", "256M", "-i", f"audio={dev}"]
                sys_map = f"{idx}:a"
                idx += 1

            if mic_map and sys_map:
                maps = ("amix", mic_map, sys_map)
            elif mic_map:
                maps = mic_map
            elif sys_map:
                maps = sys_map
            else:
                maps = None

            return inputs, maps

        elif IS_MAC:
            idx = 1
            mic_map = None
            sys_map = None
            if self.record_microphone and self.mic_device:
                mic_index = self.mic_device.split(":")[0]
                inputs += ["-f", "avfoundation", "-i", f":{mic_index}"]
                mic_map = f"{idx}:a"; idx += 1
            if self.record_system_audio and self.system_device:
                sys_index = self.system_device.split(":")[0]
                inputs += ["-f", "avfoundation", "-i", f":{sys_index}"]
                sys_map = f"{idx}:a"; idx += 1

            if mic_map and sys_map: maps = ("amix", mic_map, sys_map)
            elif mic_map: maps = mic_map
            elif sys_map: maps = sys_map
            else: maps = None
            return inputs, maps

        else:
            return [], None

    def _build_output_args(self, out_path: Path):
        return [
            "-c:v", "libx264",
            "-preset", self.preset,
            "-crf", str(self.crf),
            "-pix_fmt", "yuv420p",
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            "-y",
            str(out_path)
        ]

    def start_segment(self) -> Path:
        if self.proc:
            raise RuntimeError("Ya hay una grabación en curso.")

        seg_path = self.tmpdir / f"segment_{self.segment_idx:03d}.mp4"
        self.segment_idx += 1

        cmd = ffmpeg_cmd("-hide_banner", "-loglevel", "warning")
        cmd += self._build_video_input()

        audio_inputs, audio_map = self._build_audio_inputs()
        cmd += audio_inputs

        if audio_map is None:
            cmd += ["-map", "0:v"]
        elif isinstance(audio_map, tuple):
            _, mic_map, sys_map = audio_map
            cmd += ["-filter_complex", f"[{mic_map}][{sys_map}]amix=inputs=2:duration=longest:dropout_transition=3[aout]",
                    "-map", "0:v", "-map", "[aout]"]
        else:
            cmd += ["-map", "0:v", "-map", audio_map]

        cmd += self._build_output_args(seg_path)

        creationflags = 0x08000000 if IS_WIN else 0
        self.log_fh = open(self.log_path, "w", encoding="utf-8")
        self.proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=self.log_fh, stderr=self.log_fh, creationflags=creationflags
        )
        self.recording = True
        return seg_path

    def stop_current_segment(self) -> Optional[Path]:
        if not self.proc:
            return None
        try:
            self.proc.stdin.write(b"q"); self.proc.stdin.flush()
        except Exception:
            pass
        self.proc.wait(timeout=10)
        if self.log_fh:
            try: self.log_fh.close()
            except Exception: pass
        self.proc = None
        self.recording = False
        return self.tmpdir / f"segment_{self.segment_idx - 1:03d}.mp4"

    def concat_and_save(self, dest_folder: Path) -> Optional[Path]:
        segs = sorted(self.tmpdir.glob("segment_*.mp4"))
        if not segs:
            return None
        out_path = dest_folder / f"Screen_{timestamp()}.mp4"
        if len(segs) == 1:
            shutil.move(str(segs[0]), str(out_path))
        else:
            concat_file = self.tmpdir / "concat.txt"
            with open(concat_file, "w", encoding="utf-8") as f:
                for s in segs:
                    p = s.resolve().as_posix().replace("'", "'\\''")
                    f.write("file '" + p + "'\n")
            rc, _ = run_and_capture(ffmpeg_cmd("-hide_banner","-loglevel","error","-f","concat","-safe","0","-i",str(concat_file),
                                               "-c","copy","-movflags","+faststart","-y",str(out_path)))
            if rc != 0:
                rc2, out2 = run_and_capture(ffmpeg_cmd("-hide_banner","-loglevel","error","-f","concat","-safe","0","-i",str(concat_file),
                                                       "-c:v","libx264","-preset",self.preset,"-crf",str(self.crf),
                                                       "-c:a","aac","-b:a","192k","-movflags","+faststart","-y",str(out_path)))
                if rc2 != 0:
                    raise RuntimeError("Falló la concatenación:\n" + out2[:800])
            for s in segs:
                try: os.remove(s)
                except Exception: pass
        try: shutil.rmtree(self.tmpdir, ignore_errors=True)
        except Exception: pass
        return out_path

# ================== Interfaz ==================
class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Grabador de Pantalla (MP4)")
        self.rec = Recorder(fps=30, preset="veryfast", crf=22)

        self.start_btn = QPushButton("Iniciar")
        self.pause_btn = QPushButton("Pausar"); self.pause_btn.setEnabled(False)
        self.stop_btn  = QPushButton("Detener"); self.stop_btn.setEnabled(False)

        self.status_lbl = QLabel(f"Listo. (FFmpeg: {FFMPEG_BIN})")
        self.status_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft)

        audio_box = QGroupBox("Audio")
        self.chk_sys = QCheckBox("Grabar audio del sistema")
        self.chk_mic = QCheckBox("Grabar micrófono")

        self.cmb_sys = QComboBox(); self.cmb_sys.setEnabled(False)
        self.cmb_mic = QComboBox(); self.cmb_mic.setEnabled(False)

        self.refresh_btn = QPushButton("Refrescar")
        self.diag_btn = QPushButton("Diagnóstico")

        self.chk_sys.toggled.connect(self._on_sys_toggle)
        self.chk_mic.toggled.connect(self._on_mic_toggle)
        self.refresh_btn.clicked.connect(self._populate_audio_devices)
        self.diag_btn.clicked.connect(self._show_diag)

        self._populate_audio_devices()

        audio_layout = QVBoxLayout()
        row_sys = QHBoxLayout(); row_sys.addWidget(self.chk_sys); row_sys.addWidget(self.cmb_sys)
        row_mic = QHBoxLayout(); row_mic.addWidget(self.chk_mic); row_mic.addWidget(self.cmb_mic)
        row_aux = QHBoxLayout(); row_aux.addStretch(1); row_aux.addWidget(self.refresh_btn); row_aux.addWidget(self.diag_btn)
        audio_layout.addLayout(row_sys); audio_layout.addLayout(row_mic); audio_layout.addLayout(row_aux)
        audio_box.setLayout(audio_layout)

        btn_row = QHBoxLayout(); btn_row.addWidget(self.start_btn); btn_row.addWidget(self.pause_btn); btn_row.addWidget(self.stop_btn)

        layout = QVBoxLayout()
        layout.addWidget(audio_box); layout.addLayout(btn_row); layout.addWidget(self.status_lbl)
        self.setLayout(layout)

        self.start_btn.clicked.connect(self.on_start)
        self.pause_btn.clicked.connect(self.on_pause_resume)
        self.stop_btn.clicked.connect(self.on_stop)

        self.timer = QTimer(self); self.timer.setInterval(500); self.timer.timeout.connect(self._poll_status); self.timer.start()
        self.resize(660, 260)

    # ====== Handlers ======
    def _on_sys_toggle(self, checked: bool):
        self.cmb_sys.setEnabled(bool(checked))

    def _on_mic_toggle(self, checked: bool):
        self.cmb_mic.setEnabled(bool(checked))

    def _populate_audio_devices(self):
        self.cmb_sys.clear(); self.cmb_mic.clear()

        if IS_WIN:
            sys_devs, mic_devs = split_windows_audio_devices()

            # Placeholders
            self.cmb_sys.addItem("(Elegir dispositivo de sistema)")
            self.cmb_mic.addItem("(Elegir micrófono)")

            # Rellenar cada combo con su propia lista
            for d in sys_devs:
                friendly, alt = d["friendly"], d["alt"]
                prefer = alt if alt else friendly
                self.cmb_sys.addItem(friendly, userData=prefer)

            for d in mic_devs:
                friendly, alt = d["friendly"], d["alt"]
                prefer = alt if alt else friendly
                self.cmb_mic.addItem(friendly, userData=prefer)

            # Si no hay loopback de sistema, permitir escribir a mano
            self.cmb_sys.setEditable(len(sys_devs) == 0)
            self.cmb_mic.setEditable(len(mic_devs) == 0)

            if len(sys_devs) == 0:
                self.status_lbl.setText(
                    "No se detectó un dispositivo de 'audio del sistema'. "
                    "En Windows necesitás habilitar 'Stereo Mix' o instalar un loopback (p. ej. virtual-audio-capturer / VB-Cable)."
                )

        elif IS_MAC:
            devs = list_audio_inputs_macos()
            self.cmb_sys.addItem("(Elegir dispositivo de sistema)")
            for d in devs: self.cmb_sys.addItem(d, userData=d)
            self.cmb_mic.addItem("(Elegir micrófono)")
            for d in devs: self.cmb_mic.addItem(d, userData=d)
            self.cmb_sys.setEditable(False); self.cmb_mic.setEditable(False)
        else:
            self.cmb_sys.addItem("(no detectado)")
            self.cmb_mic.addItem("(no detectado)")
            self.cmb_sys.setEditable(False); self.cmb_mic.setEditable(False)

        # Reflejar estado de checkboxes
        self.cmb_sys.setEnabled(self.chk_sys.isChecked())
        self.cmb_mic.setEnabled(self.chk_mic.isChecked())


    def _show_diag(self):
        txt = ["==== ffmpeg -devices ====", ffmpeg_devices_text()]
        if IS_WIN:
            rc, out = run_and_capture(ffmpeg_cmd("-hide_banner", "-f", "dshow", "-list_devices", "true", "-i", "dummy"))
            txt.append("\n==== dshow -list_devices ====\n" + out)
        diag = QPlainTextEdit("\n".join(txt)); diag.setReadOnly(True); diag.setMinimumSize(720, 420)
        dlg = QWidget(); dlg.setWindowTitle("Diagnóstico FFmpeg"); lay = QVBoxLayout(dlg); lay.addWidget(diag); dlg.show()
        self._diag_win = dlg

    def _poll_status(self):
        if self.rec.proc and self.rec.proc.poll() is not None:
            if self.rec.log_fh:
                try: self.rec.log_fh.close()
                except Exception: pass
            self.rec.proc = None; self.rec.recording = False
            self.start_btn.setEnabled(True); self.pause_btn.setEnabled(False)
            self.stop_btn.setEnabled(bool(self.rec.segments)); self.pause_btn.setText("Pausar")

            msg = "La grabación se detuvo (ffmpeg terminó)."
            if self.rec.log_path.exists():
                try:
                    tail = self.rec.log_path.read_text(encoding="utf-8", errors="ignore").strip()
                    tail = tail[-1000:] if len(tail) > 1000 else tail
                    msg = "FFmpeg cerró la captura. Últimas líneas del log:\n\n" + tail
                except Exception: pass
            QMessageBox.warning(self, "FFmpeg terminó", msg)
            self.status_lbl.setText("La grabación se detuvo.")

    # ---------- Acciones ----------
    def on_start(self):
        if not have_ffmpeg():
            QMessageBox.critical(self, "FFmpeg no encontrado", f"No se encontró FFmpeg.\nBusqué en: {FFMPEG_BIN}")
            return
        if self.rec.recording:
            QMessageBox.information(self, "Grabación en curso", "Ya estás grabando.")
            return

        self.rec.record_system_audio = self.chk_sys.isChecked()
        self.rec.record_microphone = self.chk_mic.isChecked()

        sys_data = self.cmb_sys.currentData()
        mic_data = self.cmb_mic.currentData()
        sys_text = (sys_data if isinstance(sys_data, str) else self.cmb_sys.currentText()).strip()
        mic_text = (mic_data if isinstance(mic_data, str) else self.cmb_mic.currentText()).strip()

        if self.rec.record_system_audio and (not sys_text or sys_text.startswith("(")):
            QMessageBox.warning(self, "Elegí dispositivo", "Tildaste 'audio del sistema' pero no elegiste dispositivo.")
            return
        if self.rec.record_microphone and (not mic_text or mic_text.startswith("(")):
            QMessageBox.warning(self, "Elegí dispositivo", "Tildaste 'micrófono' pero no elegiste dispositivo.")
            return

        self.rec.system_device = None if not self.rec.record_system_audio else sys_text
        self.rec.mic_device     = None if not self.rec.record_microphone else mic_text

        try:
            seg_path = self.rec.start_segment()
            self.status_lbl.setText(f"Grabando… ({seg_path.name})")
            self.start_btn.setEnabled(False); self.pause_btn.setEnabled(True); self.stop_btn.setEnabled(True)
            self.pause_btn.setText("Pausar")
        except Exception as e:
            QMessageBox.critical(self, "Error al iniciar", str(e))

    def on_pause_resume(self):
        if not self.rec.recording:
            try:
                seg_path = self.rec.start_segment()
                self.status_lbl.setText(f"Grabando… ({seg_path.name})")
                self.pause_btn.setText("Pausar")
            except Exception as e:
                QMessageBox.critical(self, "Error al reanudar", str(e))
            return
        try:
            seg_path = self.rec.stop_current_segment()
            if seg_path and seg_path.exists():
                self.rec.segments.append(seg_path)
                self.status_lbl.setText(f"Pausado. Segmentos: {len(self.rec.segments)}")
                self.pause_btn.setText("Reanudar")
        except Exception as e:
            QMessageBox.critical(self, "Error al pausar", str(e))

    def on_stop(self):
        if self.rec.recording:
            try:
                seg_path = self.rec.stop_current_segment()
                if seg_path and seg_path.exists():
                    self.rec.segments.append(seg_path)
            except Exception as e:
                QMessageBox.critical(self, "Error al detener", str(e))
                return

        if not self.rec.segments:
            QMessageBox.information(self, "Sin grabación", "No hay segmentos para guardar.")
            self.start_btn.setEnabled(True); self.pause_btn.setEnabled(False); self.stop_btn.setEnabled(False)
            self.pause_btn.setText("Pausar"); self.status_lbl.setText("Listo."); return

        folder = QFileDialog.getExistingDirectory(self, "Elegí la carpeta para guardar el video final")
        if not folder:
            self.status_lbl.setText("Cancelado. Los segmentos siguen en memoria temporal."); return

        try:
            out_path = self.rec.concat_and_save(Path(folder))
            if out_path and out_path.exists():
                QMessageBox.information(self, "Listo", f"Video guardado:\n{out_path}")
                self.status_lbl.setText(f"Guardado en: {out_path}")
            else:
                QMessageBox.warning(self, "Sin archivo final", "No se pudo generar el archivo final.")
        except Exception as e:
            QMessageBox.critical(self, "Error al guardar", str(e))

        self.rec = Recorder(fps=30, preset="veryfast", crf=22)
        self.start_btn.setEnabled(True); self.pause_btn.setEnabled(False); self.stop_btn.setEnabled(False)
        self.pause_btn.setText("Pausar")

# ================== main ==================
def main():
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()

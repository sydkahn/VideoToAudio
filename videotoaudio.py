import sys
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QTabWidget,
    QLabel,
    QLineEdit,
    QPushButton,
    QFileDialog,
    QSpinBox,
    QDoubleSpinBox,
    QComboBox,
    QProgressBar,
    QTextEdit,
    QGroupBox,
    QMessageBox,
)


APP_DIR = Path(__file__).resolve().parent
YTDLP = APP_DIR / "downloader" / "yt-dlp.exe"
DOWNLOAD_DIR = APP_DIR / "Downloads"
DEFAULT_OUTPUT_DIR = APP_DIR / "Output"

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def _resolve_output_subdir(base_dir: Path, subfolder_text: str) -> Path:
    """Compute the final output directory from a user-entered subfolder.

    Sanitizes the subfolder name for Windows filesystem compatibility and
    prevents directory traversal outside ``base_dir``. If ``subfolder_text``
    is blank, returns ``base_dir`` unchanged.
    """
    base_dir = base_dir.resolve()
    subfolder_text = subfolder_text.strip()

    if not subfolder_text:
        return base_dir

    # Sanitize: replace Windows-illegal characters and path separators.
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', subfolder_text)
    # Collapse redundant separators and dots.
    safe = re.sub(r'\.+', '.', safe)
    safe = safe.strip(' .')
    # Reject anything that resolves to base_dir itself or is empty.
    if not safe or safe in (".", ".."):
        safe = "Output"

    candidate = (base_dir / safe).resolve()

    # Prevent directory traversal outside the main Output directory.
    try:
        candidate.relative_to(base_dir)
    except ValueError:
        raise RuntimeError(
            f"Output subfolder '{subfolder_text}' resolves outside the "
            f"main Output directory."
        )

    return candidate


class ProcessingWorker(QThread):
    log = Signal(str)
    progress = Signal(int)
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        source,
        is_url,
        output_dir,
        segment_minutes,
        silence_db,
        silence_seconds,
        search_seconds,
        output_name,
        mp3_bitrate,
        creator="",
        output_subfolder="",
    ):
        super().__init__()
        self.source = source
        self.is_url = is_url
        self.output_dir = Path(output_dir)
        self.segment_minutes = segment_minutes
        self.silence_db = silence_db
        self.silence_seconds = silence_seconds
        self.search_seconds = search_seconds
        self.output_name = output_name.strip()
        self.mp3_bitrate = mp3_bitrate
        self.creator = creator.strip()
        self.output_subfolder = output_subfolder.strip()

    def run_command(self, command, description):
        self.log.emit(description)

        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )

        output_lines = []
        for line in process.stdout:
            line = line.rstrip()
            if line:
                output_lines.append(line)
                self.log.emit(line)

        process.wait()

        if process.returncode != 0:
            details = "\n".join(output_lines[-20:])
            raise RuntimeError(
                f"{description} failed.\n\n{details}"
            )

        return output_lines

    def get_duration(self, filename):
        command = [
            FFPROBE,
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(filename),
        ]

        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        if result.returncode != 0:
            raise RuntimeError(
                "FFprobe could not read the audio duration.\n"
                + result.stderr
            )

        try:
            return float(result.stdout.strip())
        except ValueError:
            raise RuntimeError(
                f"FFprobe returned an invalid duration: {result.stdout}"
            )

    def detect_silences(self, filename):
        command = [
            FFMPEG,
            "-hide_banner",
            "-i", str(filename),
            "-af",
            f"silencedetect=noise={self.silence_db}dB:"
            f"d={self.silence_seconds}",
            "-f", "null",
            "NUL",
        ]

        self.log.emit("Scanning audio for quiet spots...")
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        output, _ = process.communicate()

        starts = []
        silences = []

        for line in output.splitlines():
            start_match = re.search(
                r"silence_start:\s*([0-9.]+)", line
            )
            end_match = re.search(
                r"silence_end:\s*([0-9.]+)", line
            )

            if start_match:
                starts.append(float(start_match.group(1)))

            if end_match:
                end_time = float(end_match.group(1))
                if starts:
                    start_time = starts.pop(0)
                    silences.append((start_time, end_time))

        self.log.emit(f"Found {len(silences)} quiet sections.")
        return silences

    def make_segments(self, filename, base_name):
        duration = self.get_duration(filename)

        target_length = self.segment_minutes * 60
        search_window = self.search_seconds

        cut_points = []
        current_position = 0.0

        if target_length > 0:
            silences = self.detect_silences(filename)

            while current_position + target_length < duration:
                target = current_position + target_length
                candidates = []

                for start_time, end_time in silences:
                    midpoint = (start_time + end_time) / 2

                    if (
                        midpoint > current_position + 30
                        and abs(midpoint - target) <= search_window
                    ):
                        candidates.append(midpoint)

                if candidates:
                    cut_point = min(
                        candidates,
                        key=lambda value: abs(value - target),
                    )
                else:
                    cut_point = target

                cut_points.append(cut_point)
                current_position = cut_point

        boundaries = [0.0] + cut_points + [duration]
        total_segments = len(boundaries) - 1

        if target_length <= 0:
            self.log.emit(
                "Segment length is 0 — saving the whole file without splitting."
            )
        self.log.emit(f"Preparing {total_segments} MP3 segments...")

        for index in range(total_segments):
            start_time = boundaries[index]
            end_time = boundaries[index + 1]
            segment_length = end_time - start_time

            output_file = self.output_subdir / (
                f"{base_name}_{index + 1:03d}.mp3"
            )

            if output_file.exists():
                self.log.emit(
                    f"Skipping existing file (not overwritten): "
                    f"{output_file.name}"
                )
                percent = int((index + 1) / total_segments * 100)
                self.progress.emit(percent)
                continue

            command = [
                FFMPEG,
                "-y",
                "-hide_banner",
                "-loglevel", "error",
                "-ss", str(start_time),
                "-i", str(filename),
                "-t", str(segment_length),
                "-vn",
                "-codec:a", "libmp3lame",
                "-b:a", self.mp3_bitrate,
                str(output_file),
            ]

            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )

            if result.returncode != 0:
                raise RuntimeError(
                    f"FFmpeg could not create {output_file.name}.\n"
                    f"{result.stderr}"
                )

            percent = int((index + 1) / total_segments * 100)
            self.progress.emit(percent)
            self.log.emit(f"Created: {output_file.name}")

        return total_segments

    def find_downloaded_file(self, output_lines, files_before):
        # First, use the exact path printed by yt-dlp after moving the file.
        for line in reversed(output_lines):
            candidate = Path(line.strip().strip('"'))
            if candidate.is_file():
                return candidate

        # If yt-dlp's printed path was not captured, look for a new file.
        candidates = [
            path
            for path in DOWNLOAD_DIR.iterdir()
            if path.is_file()
            and not path.name.endswith((".part", ".ytdl", ".temp"))
            and path not in files_before
        ]

        if candidates:
            return max(candidates, key=lambda path: path.stat().st_mtime)

        # Last fallback: newest completed file in Downloads.
        candidates = [
            path
            for path in DOWNLOAD_DIR.iterdir()
            if path.is_file()
            and not path.name.endswith((".part", ".ytdl", ".temp"))
        ]

        if candidates:
            return max(candidates, key=lambda path: path.stat().st_mtime)

        return None

    def run(self):
        try:
            DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
            self.output_dir.mkdir(parents=True, exist_ok=True)

            if self.is_url:
                if not YTDLP.is_file():
                    raise RuntimeError(
                        f"Could not find yt-dlp here:\n{YTDLP}"
                    )

                files_before = {
                    path for path in DOWNLOAD_DIR.iterdir() if path.is_file()
                }

                command = [
                    str(YTDLP),
                    "--no-playlist",
                    "--newline",
                    "--print", "after_move:filepath",
                    "-f", "bestaudio/best",
                    "-o",
                    str(DOWNLOAD_DIR / "%(title).200B.%(ext)s"),
                    self.source,
                ]

                output_lines = self.run_command(
                    command, "Downloading audio"
                )

                source_file = self.find_downloaded_file(
                    output_lines, files_before
                )

                if source_file is None:
                    raise RuntimeError(
                        "yt-dlp reported that the download finished, "
                        "but no downloaded file could be found in:\n"
                        f"{DOWNLOAD_DIR}"
                    )
            else:
                source_file = Path(self.source)

                if not source_file.is_file():
                    raise RuntimeError(
                        f"The selected video file does not exist:\n{source_file}"
                    )

            # Use the name entered by the user, or derive one from the source.
            base_name = self.output_name or source_file.stem
            safe_name = re.sub(r"[^A-Za-z0-9]+", "_", base_name)
            safe_name = safe_name.strip("_")[:40].rstrip("_")

            if not safe_name:
                safe_name = "Audio"

            # Prepend Creator to the MP3 filename (not the folder).
            if self.creator:
                safe_creator = re.sub(r"[^A-Za-z0-9]+", "_", self.creator)
                safe_creator = safe_creator.strip("_")[:30].rstrip("_")
                if safe_creator:
                    filename_base = f"{safe_creator}-{safe_name}"
                else:
                    filename_base = safe_name
            else:
                filename_base = safe_name

            # Compute the final output directory from the user-entered
            # Output Subfolder. Falls back to the main Output directory
            # when the subfolder is blank.
            self.output_subdir = _resolve_output_subdir(
                self.output_dir, self.output_subfolder
            )
            self.output_subdir.mkdir(parents=True, exist_ok=True)

            self.log.emit(f"Source file: {source_file.name}")

            # Best-effort temp directory. On Windows, cleanup can fail if
            # file handles are still open (e.g. on network drives). Wrap in
            # try/finally so cleanup errors do not fail the whole job.
            temp_directory = tempfile.mkdtemp(
                prefix="videotoaudio_", dir=str(self.output_dir)
            )
            try:
                temp_mp3 = Path(temp_directory) / "working_audio.mp3"

                conversion_command = [
                    FFMPEG,
                    "-y",
                    "-hide_banner",
                    "-i", str(source_file),
                    "-vn",
                    "-codec:a", "libmp3lame",
                    "-b:a", self.mp3_bitrate,
                    str(temp_mp3),
                ]

                self.run_command(
                    conversion_command,
                    "Converting source audio to MP3",
                )

                segment_count = self.make_segments(
                    temp_mp3, filename_base
                )
            finally:
                # Best-effort cleanup; log but do not raise on failure.
                try:
                    shutil.rmtree(temp_directory, ignore_errors=True)
                except Exception as cleanup_error:
                    self.log.emit(
                        f"WARNING: Could not clean up temp files: "
                        f"{cleanup_error}"
                    )

            self.progress.emit(100)
            self.finished_ok.emit(
                "Finished successfully!\n\n"
                f"Created {segment_count} MP3 segments.\n\n"
                f"Saved in:\n{self.output_subdir}"
            )

        except Exception as error:
            self.failed.emit(str(error))


class DownloadWorker(QThread):
    """Worker that downloads a video file (not audio-only) via yt-dlp."""

    log = Signal(str)
    progress = Signal(int)
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(self, url, output_dir, quality="best", short_name=""):
        super().__init__()
        self.url = url.strip()
        self.output_dir = Path(output_dir)
        self.quality = quality
        self.short_name = short_name.strip()

    def run(self):
        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)

            if not YTDLP.is_file():
                raise RuntimeError(f"Could not find yt-dlp here:\n{YTDLP}")

            # Format selector: prefer best video+audio, fall back to best.
            if self.quality == "best":
                fmt = "bestvideo+bestaudio/best"
            elif self.quality == "1080p":
                fmt = ("bestvideo[height<=1080]+bestaudio/"
                       "best[height<=1080]/best")
            elif self.quality == "720p":
                fmt = ("bestvideo[height<=720]+bestaudio/"
                       "best[height<=720]/best")
            elif self.quality == "480p":
                fmt = ("bestvideo[height<=480]+bestaudio/"
                       "best[height<=480]/best")
            else:
                fmt = "best"

            output_template = str(self.output_dir / "%(title).200B.%(ext)s")

            if self.short_name:
                safe_name = re.sub(r"[^A-Za-z0-9]+", "_", self.short_name)
                safe_name = safe_name.strip("_")[:60].rstrip("_")
                if not safe_name:
                    safe_name = "video"
                output_template = str(self.output_dir / f"{safe_name}.%(ext)s")

            command = [
                str(YTDLP),
                "--no-playlist",
                "--newline",
                "--print", "after_move:filepath",
                "-f", fmt,
                "-o", output_template,
                self.url,
            ]

            self.log.emit("Downloading video...")

            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )

            output_lines = []
            for line in process.stdout:
                line = line.rstrip()
                if line:
                    output_lines.append(line)
                    self.log.emit(line)

            process.wait()

            if process.returncode != 0:
                details = "\n".join(output_lines[-20:])
                raise RuntimeError(f"Download failed.\n\n{details}")

            # Locate the downloaded file from yt-dlp's printed path.
            source_file = None
            for line in reversed(output_lines):
                candidate = Path(line.strip().strip('"'))
                if candidate.is_file():
                    source_file = candidate
                    break

            # Fallback: newest completed file in the output directory.
            if source_file is None:
                candidates = [
                    path for path in self.output_dir.iterdir()
                    if path.is_file()
                    and not path.name.endswith((".part", ".ytdl", ".temp"))
                ]
                if candidates:
                    source_file = max(
                        candidates, key=lambda path: path.stat().st_mtime
                    )

            if source_file is None:
                raise RuntimeError(
                    "Download finished, but no file could be found in:\n"
                    f"{self.output_dir}"
                )

            self.progress.emit(100)
            self.finished_ok.emit(
                "Video download finished!\n\n"
                f"Saved to:\n{source_file}"
            )

        except Exception as error:
            self.failed.emit(str(error))


class VideoToAudio(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("VideoToAudio")
        self.resize(760, 680)
        self.worker = None

        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        DEFAULT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)

        title = QLabel("VideoToAudio")
        title.setStyleSheet("font-size: 24px; font-weight: bold;")
        main_layout.addWidget(title)

        subtitle = QLabel(
            "Download, convert and split audio into MP3 segments"
        )
        main_layout.addWidget(subtitle)

        self.tabs = QTabWidget()
        main_layout.addWidget(self.tabs)

        # Download tab
        download_tab = QWidget()
        download_layout = QVBoxLayout(download_tab)
        download_layout.addWidget(QLabel("Video URL:"))

        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("Paste a YouTube URL here")
        download_layout.addWidget(self.url_input)

        self.download_button = QPushButton("Download and Process")
        self.download_button.clicked.connect(self.start_download)
        download_layout.addWidget(self.download_button)
        download_layout.addStretch()

        self.tabs.addTab(download_tab, "Download & Process")

        # Existing video tab
        video_tab = QWidget()
        video_layout = QVBoxLayout(video_tab)
        video_layout.addWidget(
            QLabel("Select an existing video or audio file:")
        )

        file_row = QHBoxLayout()
        self.file_input = QLineEdit()
        self.file_input.setPlaceholderText(
            "Choose an MP4, WebM, MKV, MP3 or other media file"
        )

        browse_button = QPushButton("Browse...")
        browse_button.clicked.connect(self.browse_file)

        file_row.addWidget(self.file_input)
        file_row.addWidget(browse_button)
        video_layout.addLayout(file_row)

        self.process_button = QPushButton("Process Existing File")
        self.process_button.clicked.connect(self.start_existing)
        video_layout.addWidget(self.process_button)
        video_layout.addStretch()

        self.tabs.addTab(video_tab, "Process Existing File")

        # Download video tab
        video_download_tab = QWidget()
        video_download_layout = QVBoxLayout(video_download_tab)

        video_download_layout.addWidget(
            QLabel("Video URL to download:")
        )

        self.video_url_input = QLineEdit()
        self.video_url_input.setPlaceholderText(
            "Paste a YouTube or other video URL here"
        )
        video_download_layout.addWidget(self.video_url_input)

        # Quality
        quality_row = QHBoxLayout()
        quality_row.addWidget(QLabel("Quality:"))
        self.video_quality = QComboBox()
        self.video_quality.addItem("Best quality", "best")
        self.video_quality.addItem("1080p", "1080p")
        self.video_quality.addItem("720p", "720p")
        self.video_quality.addItem("480p", "480p")
        self.video_quality.setCurrentIndex(0)
        quality_row.addWidget(self.video_quality)
        quality_row.addStretch()
        video_download_layout.addLayout(quality_row)

        # Output folder
        video_output_row = QHBoxLayout()
        video_output_row.addWidget(QLabel("Save to folder:"))

        self.video_output_input = QLineEdit(str(DEFAULT_OUTPUT_DIR))
        video_output_browse_button = QPushButton("Browse...")
        video_output_browse_button.clicked.connect(self.browse_video_output)

        video_output_row.addWidget(self.video_output_input)
        video_output_row.addWidget(video_output_browse_button)
        video_download_layout.addLayout(video_output_row)

        # Optional short name for the downloaded video file.
        video_name_row = QHBoxLayout()
        video_name_row.addWidget(QLabel("Short file name (optional):"))
        self.video_output_name_input = QLineEdit()
        self.video_output_name_input.setMaxLength(60)
        self.video_output_name_input.setPlaceholderText(
            "Optional — e.g. My_Video (leave blank to use the source title)"
        )
        self.video_output_name_input.setToolTip(
            "Keeps ridiculous long YouTube titles from becoming the file name. "
            "Leave blank to use the video's original title."
        )
        video_name_row.addWidget(self.video_output_name_input)
        video_download_layout.addLayout(video_name_row)

        self.video_download_button = QPushButton("Download Video")
        self.video_download_button.clicked.connect(self.start_download_video)
        video_download_layout.addWidget(self.video_download_button)
        video_download_layout.addStretch()

        self.tabs.addTab(video_download_tab, "Download Video")

        # Short output name
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Short name for MP3 files:"))
        self.output_name_input = QLineEdit()
        self.output_name_input.setMaxLength(40)
        self.output_name_input.setPlaceholderText(
            "Optional — e.g. House_Mix (leave blank to use source title)"
        )
        self.output_name_input.setToolTip(
            "This becomes the name of each MP3 segment. Keep it short for car stereos."
        )
        name_row.addWidget(self.output_name_input)
        main_layout.addLayout(name_row)

        # Creator field
        creator_row = QHBoxLayout()
        creator_row.addWidget(QLabel("Creator:"))
        self.creator_input = QLineEdit()
        self.creator_input.setMaxLength(30)
        self.creator_input.setPlaceholderText(
            "Optional — e.g. John_Doe (prepended to MP3 filename)"
        )
        creator_row.addWidget(self.creator_input)
        main_layout.addLayout(creator_row)

        # Output Subfolder field
        subfolder_row = QHBoxLayout()
        subfolder_row.addWidget(QLabel("Output Subfolder:"))
        self.subfolder_input = QLineEdit()
        self.subfolder_input.setMaxLength(100)
        self.subfolder_input.setPlaceholderText(
            "Optional — e.g. My_Project (saved inside main Output folder)"
        )
        self.subfolder_input.setToolTip(
            "Manually entered subfolder name inside the main Output folder. "
            "Leave blank to save directly in the main Output folder."
        )
        subfolder_row.addWidget(self.subfolder_input)
        main_layout.addLayout(subfolder_row)

        # Resolved output path display
        self.resolved_output_label = QLabel()
        self.resolved_output_label.setStyleSheet(
            "color: #666; font-size: 11px; font-style: italic;"
        )
        main_layout.addWidget(self.resolved_output_label)

        # Processing settings
        settings_group = QGroupBox("Processing Settings")
        settings_layout = QVBoxLayout(settings_group)

        bitrate_row = QHBoxLayout()
        bitrate_row.addWidget(QLabel("MP3 quality:"))
        self.bitrate = QComboBox()
        self.bitrate.addItem("128 kbps", "128k")
        self.bitrate.addItem("192 kbps", "192k")
        self.bitrate.addItem("256 kbps", "256k")
        self.bitrate.addItem("320 kbps", "320k")
        self.bitrate.setCurrentIndex(1)
        self.bitrate.setToolTip(
            "Higher bitrates use more storage space. 192 kbps is the default."
        )
        bitrate_row.addWidget(self.bitrate)
        bitrate_row.addStretch()
        settings_layout.addLayout(bitrate_row)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Segment length (minutes):"))
        self.minutes = QSpinBox()
        self.minutes.setRange(0, 180)
        self.minutes.setValue(10)
        self.minutes.setToolTip(
            "Length of each MP3 segment in minutes. Set to 0 to save the "
            "whole file without splitting."
        )
        row1.addWidget(self.minutes)
        row1.addStretch()
        settings_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Silence threshold (dB):"))
        self.threshold = QDoubleSpinBox()
        self.threshold.setRange(-60, 0)
        self.threshold.setValue(-35.0)
        self.threshold.setDecimals(1)
        row2.addWidget(self.threshold)
        row2.addStretch()
        settings_layout.addLayout(row2)

        row3 = QHBoxLayout()
        row3.addWidget(QLabel("Minimum silence (seconds):"))
        self.silence_length = QDoubleSpinBox()
        self.silence_length.setRange(0.1, 10.0)
        self.silence_length.setValue(1.5)
        self.silence_length.setSingleStep(0.5)
        row3.addWidget(self.silence_length)
        row3.addStretch()
        settings_layout.addLayout(row3)

        row4 = QHBoxLayout()
        row4.addWidget(QLabel("Search around cut (seconds):"))
        self.search_window = QSpinBox()
        self.search_window.setRange(0, 300)
        self.search_window.setValue(60)
        row4.addWidget(self.search_window)
        row4.addStretch()
        settings_layout.addLayout(row4)

        main_layout.addWidget(settings_group)

        # Output folder
        output_row = QHBoxLayout()
        output_row.addWidget(QLabel("Output folder:"))

        self.output_input = QLineEdit(str(DEFAULT_OUTPUT_DIR))
        output_browse_button = QPushButton("Browse...")
        output_browse_button.clicked.connect(self.browse_output)

        output_row.addWidget(self.output_input)
        output_row.addWidget(output_browse_button)
        main_layout.addLayout(output_row)

        # Wire up real-time output path display updates.
        self.subfolder_input.textChanged.connect(
            self.update_resolved_output_path
        )
        self.output_input.textChanged.connect(
            self.update_resolved_output_path
        )
        # Initialize the display.
        self.update_resolved_output_path()

        # Progress and log
        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)
        main_layout.addWidget(self.progress_bar)

        main_layout.addWidget(QLabel("Activity Log:"))
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        main_layout.addWidget(self.log_box)

        self.statusBar().showMessage("Ready")

        if not YTDLP.is_file():
            self.write_log(
                f"WARNING: yt-dlp.exe not found:\n{YTDLP}"
            )
        if not FFMPEG:
            self.write_log("ERROR: FFmpeg was not found in PATH.")
        if not FFPROBE:
            self.write_log("ERROR: FFprobe was not found in PATH.")

    def write_log(self, message):
        self.log_box.append(message)

    def browse_file(self):
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Select Media File",
            "",
            (
                "Media files (*.mp4 *.webm *.mkv *.mov *.avi "
                "*.mp3 *.m4a *.aac *.wav *.flac *.opus);;"
                "All files (*.*)"
            ),
        )

        if filename:
            self.file_input.setText(filename)

    def browse_output(self):
        folder = QFileDialog.getExistingDirectory(
            self,
            "Select Output Folder",
            self.output_input.text(),
        )

        if folder:
            self.output_input.setText(folder)

    def browse_video_output(self):
        folder = QFileDialog.getExistingDirectory(
            self,
            "Select Output Folder",
            self.video_output_input.text(),
        )

        if folder:
            self.video_output_input.setText(folder)

    def update_resolved_output_path(self):
        """Refresh the displayed final output path label."""
        main_output = self.output_input.text().strip()
        subfolder = self.subfolder_input.text().strip()

        if not main_output:
            self.resolved_output_label.setText(
                "Final output path: (main output folder not set)"
            )
            return

        try:
            base = Path(main_output).resolve()
            final = _resolve_output_subdir(base, subfolder)
            self.resolved_output_label.setText(
                f"Final output path: {final}"
            )
        except Exception as error:
            self.resolved_output_label.setText(
                f"Final output path: error — {error}"
            )

    def start_download(self):
        url = self.url_input.text().strip()

        if not url:
            QMessageBox.warning(
                self, "Missing URL", "Please enter a video URL."
            )
            return

        if not YTDLP.is_file():
            QMessageBox.critical(
                self, "Missing yt-dlp", f"Could not find:\n{YTDLP}"
            )
            return

        self.start_worker(url, True)

    def start_existing(self):
        filename = self.file_input.text().strip()

        if not filename:
            QMessageBox.warning(
                self, "Missing File", "Please select a media file."
            )
            return

        if not Path(filename).is_file():
            QMessageBox.warning(
                self, "File Not Found",
                "The selected file does not exist.",
            )
            return

        self.start_worker(filename, False)

    def start_worker(self, source, is_url):
        if not FFMPEG or not FFPROBE:
            QMessageBox.critical(
                self,
                "FFmpeg Missing",
                "FFmpeg and FFprobe must both be available in PATH.",
            )
            return

        output_folder = self.output_input.text().strip()
        if not output_folder:
            QMessageBox.warning(
                self, "Missing Output Folder",
                "Please choose an output folder.",
            )
            return

        self.log_box.clear()
        self.progress_bar.setValue(0)
        self.download_button.setEnabled(False)
        self.process_button.setEnabled(False)
        self.statusBar().showMessage("Working...")

        self.worker = ProcessingWorker(
            source=source,
            is_url=is_url,
            output_dir=output_folder,
            segment_minutes=self.minutes.value(),
            silence_db=self.threshold.value(),
            silence_seconds=self.silence_length.value(),
            search_seconds=self.search_window.value(),
            output_name=self.output_name_input.text(),
            mp3_bitrate=self.bitrate.currentData(),
            creator=self.creator_input.text(),
            output_subfolder=self.subfolder_input.text(),
        )

        self.worker.log.connect(self.write_log)
        self.worker.progress.connect(self.progress_bar.setValue)
        self.worker.finished_ok.connect(self.processing_finished)
        self.worker.failed.connect(self.processing_failed)
        self.worker.start()

    def start_download_video(self):
        url = self.video_url_input.text().strip()

        if not url:
            QMessageBox.warning(
                self, "Missing URL", "Please enter a video URL."
            )
            return

        if not YTDLP.is_file():
            QMessageBox.critical(
                self, "Missing yt-dlp", f"Could not find:\n{YTDLP}"
            )
            return

        output_folder = self.video_output_input.text().strip()
        if not output_folder:
            QMessageBox.warning(
                self, "Missing Output Folder",
                "Please choose an output folder.",
            )
            return

        self.log_box.clear()
        self.progress_bar.setValue(0)
        self.download_button.setEnabled(False)
        self.process_button.setEnabled(False)
        self.video_download_button.setEnabled(False)
        self.statusBar().showMessage("Downloading video...")

        self.worker = DownloadWorker(
            url=url,
            output_dir=output_folder,
            quality=self.video_quality.currentData(),
            short_name=self.video_output_name_input.text(),
        )

        self.worker.log.connect(self.write_log)
        self.worker.progress.connect(self.progress_bar.setValue)
        self.worker.finished_ok.connect(self.processing_finished)
        self.worker.failed.connect(self.processing_failed)
        self.worker.finished.connect(
            lambda: self.enable_buttons(include_video_download=True)
        )
        self.worker.start()

    def enable_buttons(self, include_video_download=False):
        self.download_button.setEnabled(True)
        self.process_button.setEnabled(True)
        if include_video_download:
            self.video_download_button.setEnabled(True)

    def processing_finished(self, message):
        self.enable_buttons()
        self.statusBar().showMessage("Finished")
        self.write_log("\n" + message)
        QMessageBox.information(self, "VideoToAudio", message)

    def processing_failed(self, message):
        self.enable_buttons()
        self.statusBar().showMessage("Error")
        self.write_log("\nERROR: " + message)
        QMessageBox.critical(self, "Processing Error", message)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = VideoToAudio()
    window.show()
    sys.exit(app.exec())

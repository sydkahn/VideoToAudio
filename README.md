# VideoToAudio

**A Windows desktop tool for downloading media, extracting audio, and splitting it into MP3 tracks at silence-aware boundaries.**

> **Collaboration:** Created collaboratively by **Syd Kahn** and **ChatGPT (OpenAI)**. Syd Kahn is the project owner and maintainer. ChatGPT assisted with application design, Python implementation, debugging, and documentation. This is an independent project, not an official OpenAI product.

## Project summary

VideoToAudio combines three tasks in one PySide6 application:

1. Download audio from a supplied media URL using `yt-dlp`.
2. Convert the audio to MP3 using FFmpeg.
3. Split the MP3 into numbered tracks, choosing nearby quiet sections as cut points when possible.

It can also process an audio or video file that is already on the computer.

The application is intended for Windows 10/11. It was developed and tested in a Windows 11 environment with Python 3.12.

## Why this project exists

This project was created to make LibriVox audiobooks easier to use on devices that play MP3 tracks one at a time, such as car stereos and older MP3 players. LibriVox offers free public-domain audiobooks, but their recordings are often delivered as one very long file per book. VideoToAudio downloads (or takes) that media, extracts the audio, and splits it into numbered MP3 tracks at quiet points — so each chapter or section becomes its own track that plays in order and is easy to navigate.

## Features

- **Download & Process:** Enter a media URL; `yt-dlp` downloads the best available audio stream.
- **Download Video:** Download the full video file (not audio-only) from a URL, with quality options from best down to 480p, and an optional short file name to avoid ridiculous long YouTube titles.
- **Process Existing File:** Select a local video or audio file.
- **Silence-aware splitting:** FFmpeg detects quiet sections. The application looks for a quiet section near each target segment boundary.
- **Adjustable MP3 quality:** 128, 192, 256, or 320 kbps (192 kbps is the default).
- **Adjustable segment length:** 0–180 minutes (10 minutes is the default). Set to **0** to save the whole file as a single MP3 with no splitting.
- **Adjustable silence detection:** Threshold, minimum silence duration, and search window.
- **Short output names:** Supply a short base name such as `House_Mix`; tracks are named `House_Mix_001.mp3`, `House_Mix_002.mp3`, and so on.
- **Output folder selection**, progress indicator, and activity log.

### Default processing settings

| Setting | Default |
|---|---:|
| MP3 bitrate | 192 kbps |
| Segment length | 10 minutes (set to 0 for no splitting — whole file saved as one MP3) |
| Silence threshold | -35 dB |
| Minimum silence | 1.5 seconds |
| Search window around target cut | ±60 seconds |
| Maximum entered output-name length | 40 characters |
| Maximum entered creator length | 30 characters |

If no short output name is entered, the application derives a cleaned-up name from the source filename.

## Requirements

Install these separately:

- **Windows 10 or Windows 11**
- **Python 3.12** (Python 3.12.10 was used during development)
- **FFmpeg and FFprobe**, available on the Windows `PATH`
- **yt-dlp** (external dependency), placed at `downloader\yt-dlp.exe`
- Python package **PySide6** (install via `pip install -r requirements.txt`)

### yt-dlp (external dependency)

yt-dlp is a third-party command-line media downloader and is **not** included
in this repository. You must download it separately and place the executable
at:

```
downloader\yt-dlp.exe
```

Official project: https://github.com/yt-dlp/yt-dlp

To obtain the Windows executable:

1. Go to the yt-dlp **Releases** page:
   https://github.com/yt-dlp/yt-dlp/releases
2. Download the latest Windows executable, typically named `yt-dlp.exe`.
3. Save it into the project folder as:
   ```
   downloader\yt-dlp.exe
   ```

The application checks for `downloader\yt-dlp.exe` when you use the
**Download & Process** tab and will warn you if it is missing.

The repository does not include the `yt-dlp.exe` binary, FFmpeg, downloaded
media, generated MP3s, or a Python virtual environment. Keeping those out of
source control makes the repository smaller and allows the tools to be
updated independently.

## Installation

### 1. Get the project

Clone the repository:

```powershell
####@@@@@@@@@@@@@@@@@@@
git clone https://github.com/sydkahn/VideoToAudio.git
cd VideoToAudio
```

Alternatively, use GitHub's **Code → Download ZIP**, extract the ZIP, and open PowerShell in the extracted `VideoToAudio` folder.

### 2. Create and activate a Python virtual environment

```powershell
####@@@@@@@@@@@@@@@@@@@
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks activation scripts, allow it for the current PowerShell window only, then activate:

```powershell
####@@@@@@@@@@@@@@@@@@@
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

### 3. Install the Python package

```powershell
####@@@@@@@@@@@@@@@@@@@
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Install FFmpeg and FFprobe

Install FFmpeg for Windows and add the folder containing `ffmpeg.exe` and `ffprobe.exe` to the Windows `PATH`.

Close and reopen PowerShell after changing `PATH`. Verify that both commands work:

```powershell
####@@@@@@@@@@@@@@@@@@@
ffmpeg -version
ffprobe -version
```

The application checks for both programs when it starts.

### 5. Install yt-dlp

Create the downloader folder if it does not already exist, then download the Windows executable from the official yt-dlp release page:

https://github.com/yt-dlp/yt-dlp/releases

Save the executable as:

`downloader\yt-dlp.exe`

The expected project layout is:

```text
VideoToAudio\
    videotoaudio.py
    requirements.txt
    README.md
    .gitignore
    downloader\
        yt-dlp.exe       # downloaded separately; not committed
    .venv\               # created locally; not committed
    Downloads\           # created by the app; not committed
    Output\              # created by the app; not committed
```

## How to use

### Start the application

Open PowerShell in the project folder:

```powershell
####@@@@@@@@@@@@@@@@@@@
cd H:\VideoToAudio
.\.venv\Scripts\Activate.ps1
python .\videotoaudio.py
```

If you cloned the repository somewhere else, use that folder instead of `H:\VideoToAudio`.

### Download a URL and process it

1. Open the **Download & Process** tab.
2. Paste the media URL into the URL field.
3. Enter a short output name, for example `House_Mix`.
4. Optionally enter a Creator name, for example `John_Doe`.
5. Optionally enter an Output Subfolder, for example `My_Project`.
6. Choose MP3 quality: 128, 192, 256, or 320 kbps.
6. Set the segment length and silence-detection options as desired.
7. Confirm the output folder.
8. Click **Download and Process**.
9. Follow progress and messages in the Activity Log.
9. Find the finished MP3 tracks in the Output Subfolder inside the
   selected output folder (or directly in the output folder if no
   subfolder was entered).

### Process a file already on the computer

1. Open the **Process Existing File** tab.
2. Click **Browse...** and select a supported media file.
3. Enter a short output name if desired.
4. Optionally enter a Creator name if desired.
5. Optionally enter an Output Subfolder if desired.
5. Choose MP3 quality and the processing settings.
6. Confirm the output folder.
7. Click **Process Existing File**.
8. Find the numbered MP3 tracks in the Output Subfolder inside the
   selected output folder (or directly in the output folder if no
   subfolder was entered).

The file picker includes common formats such as MP4, WebM, MKV, MOV, AVI, MP3, M4A, AAC, WAV, FLAC, and Opus. Actual input support depends on the codecs available in the installed FFmpeg build.

### Download a video file

1. Open the **Download Video** tab.
2. Paste the media URL (for example, a YouTube video) into the URL field.
3. Choose a quality: Best quality, 1080p, 720p, or 480p.
4. Optionally enter a **Short file name** to keep long YouTube titles from becoming the file name. Leave blank to use the video's original title.
5. Confirm the output folder.
6. Click **Download Video**.
7. Follow progress and messages in the Activity Log.
8. Find the finished video file in the selected output folder.

### Output filenames and folder organization

MP3 segments are saved in the Output Subfolder inside the selected Output
folder. The Output Subfolder is entered manually; if left blank, files are
saved directly in the main Output folder.

The MP3 filename combines the optional Creator value with the Short Name:

-   If **Creator** is blank: `<Short_Name>_001.mp3`
-   If **Creator** is set: `<Creator>-<Short_Name>_001.mp3`

For example, with Creator `John_Doe`, Short Name `House_Mix`, and Output
Subfolder `My_Project`:

```text
Output\
    My_Project\
        John_Doe-House_Mix_001.mp3
        John_Doe-House_Mix_002.mp3
        John_Doe-House_Mix_003.mp3
        ...
```

Multiple projects and titles can share the same Output Subfolder. The
subfolder is created automatically when processing begins.

If an MP3 segment already exists in the subfolder, it is not overwritten.
The application skips that file and logs a message in the Activity Log.

The Output Subfolder name is sanitized for Windows filesystem
compatibility, and paths that would escape the main Output directory are
rejected.

## Project files

| File or folder | Purpose |
|---|---|
| `videotoaudio.py` | Main PySide6 application |
| `requirements.txt` | Python dependencies |
| `downloader/` | Location for the separately downloaded `yt-dlp.exe` |
| `Downloads/` | Downloaded source media |
| `Output/<subfolder>/` | Finished MP3 segments, inside the manually entered Output Subfolder |
| `.venv/` | Local Python virtual environment |

## Troubleshooting

### The app says FFmpeg or FFprobe was not found

Make sure both executables are installed and their containing folder is on the Windows `PATH`. Restart PowerShell and the application after updating `PATH`.

### The app says yt-dlp.exe is missing

Confirm that the file exists at:

`downloader\yt-dlp.exe`

The executable is downloaded separately from the official yt-dlp releases.

### PowerShell will not activate `.venv`

Run the process-scoped execution-policy command shown in Installation step 2, then activate the environment again.

### The output filenames are too long

Enter a short base name in **Short name for MP3 files**, such as `RoadTrip` or `House_Mix`. The application adds the three-digit track number automatically.

## Legal and responsible use

Only download media that you own, have permission to download, or are otherwise legally entitled to access. Respect the terms of service and copyright rules that apply to the source.

## License

No open-source license has been selected yet. Until a license is added, the source code remains under the copyright of its owner and should not be assumed to be available for reuse or redistribution.

## Acknowledgments

- **Syd Kahn** — project owner, direction, testing, and feedback.
- **ChatGPT (OpenAI)** — collaborative assistance with design, implementation, debugging, and project documentation.
- **LibriVox** — the inspiration for this project: free public-domain audiobooks delivered as long recordings that benefit from being split into numbered MP3 tracks.
- **yt-dlp** — media downloading.
- **FFmpeg** — audio conversion, probing, and silence detection.
- **Qt for Python (PySide6)** — desktop user interface.

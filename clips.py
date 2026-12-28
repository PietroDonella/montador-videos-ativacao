"""Leitura da pasta, validação e normalização/cache dos clipes de fundo."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterable

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm"}
AUDIO_EXTENSIONS = {".ogg", ".mp3", ".wav", ".m4a"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

ProgressCallback = Callable[[str, float, str], None]


class MediaError(RuntimeError):
    """Erro de leitura ou conversão de mídia."""


@dataclass
class ClipInfo:
    path: Path
    duration: float
    width: int
    height: int
    fps: float
    readable: bool = True
    error: str | None = None
    cache_path: Path | None = None

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def resolution_label(self) -> str:
        if self.width and self.height:
            return f"{self.width}x{self.height}"
        return "—"

    @property
    def duration_label(self) -> str:
        return format_duration(self.duration)


def format_duration(seconds: float) -> str:
    if seconds is None or seconds < 0:
        return "—"
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:d}:{secs:02d}"


def which_tool(name: str) -> str | None:
    return shutil.which(name)


@lru_cache(maxsize=1)
def ffmpeg_version() -> tuple[int, int]:
    ffmpeg = which_tool("ffmpeg")
    if not ffmpeg:
        return (0, 0)
    result = _run([ffmpeg, "-version"], timeout=20)
    text = (result.stdout or "") + (result.stderr or "")
    match = re.search(r"ffmpeg version (\d+)(?:\.(\d+))?", text)
    if not match:
        return (0, 0)
    major = int(match.group(1))
    minor = int(match.group(2) or 0)
    return (major, minor)


@lru_cache(maxsize=1)
def preferred_encoder() -> str:
    """Usa NVENC quando o teste rápido funciona; senão, libx264."""
    ffmpeg = which_tool("ffmpeg")
    if not ffmpeg:
        return "libx264"
    result = _run(
        [
            ffmpeg,
            "-hide_banner",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=256x144:d=0.2:r=30",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "h264_nvenc",
            "-f",
            "null",
            "-",
        ],
        timeout=20,
    )
    if result.returncode == 0:
        return "h264_nvenc"
    return "libx264"


def video_encode_args(*, final: bool = False, encoder: str | None = None) -> list[str]:
    chosen = encoder or preferred_encoder()
    if chosen == "h264_nvenc":
        cq = "21" if final else "19"
        return [
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p4",
            "-rc",
            "vbr",
            "-cq",
            cq,
            "-b:v",
            "0",
        ]
    crf = "20" if final else "18"
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", crf]


def fps_mode_args() -> list[str]:
    major, _minor = ffmpeg_version()
    if major >= 5:
        return ["-fps_mode", "cfr"]
    return ["-vsync", "cfr"]


def filter_complex_file_args(script_path: Path) -> list[str]:
    """FFmpeg 7.1+ lê o grafo com -/filter_complex; versões antigas usam -filter_complex_script."""
    major, minor = ffmpeg_version()
    if major > 7 or (major == 7 and minor >= 1) or major >= 8:
        return ["-/filter_complex", str(script_path)]
    return ["-filter_complex_script", str(script_path)]


def ffmpeg_available() -> tuple[bool, str]:
    ffmpeg = which_tool("ffmpeg")
    ffprobe = which_tool("ffprobe")
    if ffmpeg and ffprobe:
        return True, ffmpeg
    missing = []
    if not ffmpeg:
        missing.append("ffmpeg")
    if not ffprobe:
        missing.append("ffprobe")
    return False, " e ".join(missing) + " não encontrado(s) no PATH"


def _run(
    args: list[str],
    *,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def probe_json(path: Path) -> dict:
    ffprobe = which_tool("ffprobe")
    if not ffprobe:
        raise MediaError("ffprobe não encontrado. Instale o FFmpeg e reinicie o aplicativo.")
    result = _run(
        [
            ffprobe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        timeout=60,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "arquivo ilegível").strip()
        raise MediaError(detail.splitlines()[-1] if detail else "arquivo ilegível")
    try:
        return json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise MediaError("não foi possível ler os metadados") from exc


def _parse_fps(value: str | None) -> float:
    if not value or value in {"0/0", "N/A"}:
        return 0.0
    if "/" in value:
        num, den = value.split("/", 1)
        try:
            denominator = float(den)
            return float(num) / denominator if denominator else 0.0
        except ValueError:
            return 0.0
    try:
        return float(value)
    except ValueError:
        return 0.0


def _first_stream(data: dict, codec_type: str) -> dict | None:
    for stream in data.get("streams") or []:
        if stream.get("codec_type") == codec_type:
            return stream
    return None


def _duration_from_probe(data: dict, stream: dict | None) -> float:
    candidates: list[float] = []
    for source in (stream or {}, data.get("format") or {}):
        raw = source.get("duration")
        if raw in (None, "N/A", ""):
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if value > 0:
            candidates.append(value)
    return max(candidates) if candidates else 0.0


def probe_video(path: Path) -> ClipInfo:
    data = probe_json(path)
    stream = _first_stream(data, "video")
    if not stream:
        raise MediaError("o arquivo não contém faixa de vídeo")
    duration = _duration_from_probe(data, stream)
    if duration <= 0:
        raise MediaError("duração do vídeo indisponível")
    width = int(stream.get("width") or 0)
    height = int(stream.get("height") or 0)
    fps = _parse_fps(stream.get("avg_frame_rate")) or _parse_fps(stream.get("r_frame_rate"))
    return ClipInfo(
        path=path,
        duration=duration,
        width=width,
        height=height,
        fps=fps,
    )


def probe_audio_duration(path: Path) -> float:
    data = probe_json(path)
    stream = _first_stream(data, "audio")
    if not stream:
        raise MediaError("o arquivo não contém faixa de áudio")
    duration = _duration_from_probe(data, stream)
    if duration <= 0:
        raise MediaError("duração do áudio indisponível")
    return duration


def probe_image(path: Path) -> tuple[int, int]:
    data = probe_json(path)
    stream = _first_stream(data, "video")
    if not stream:
        raise MediaError("a imagem não pôde ser lida")
    return int(stream.get("width") or 0), int(stream.get("height") or 0)


def list_video_files(folder: Path) -> list[Path]:
    if not folder.exists() or not folder.is_dir():
        return []
    files = [
        path
        for path in folder.iterdir()
        if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS
    ]
    return sorted(files, key=lambda item: item.name.lower())


def inspect_background_folder(folder: Path) -> tuple[list[ClipInfo], list[str]]:
    """Lista os clipes da pasta. Arquivos ilegíveis entram nos avisos e são pulados."""
    warnings: list[str] = []
    if not folder.exists():
        warnings.append(f"A pasta não existe: {folder}")
        return [], warnings
    if not folder.is_dir():
        warnings.append(f"O caminho informado não é uma pasta: {folder}")
        return [], warnings

    files = list_video_files(folder)
    if not files:
        warnings.append(
            "Nenhum vídeo encontrado. Coloque arquivos .mp4, .mov, .mkv ou .webm na pasta de fundos."
        )
        return [], warnings

    clips: list[ClipInfo] = []
    for path in files:
        try:
            clips.append(probe_video(path))
        except (MediaError, OSError, subprocess.TimeoutExpired) as exc:
            warnings.append(f"Arquivo ignorado ({path.name}): {exc}")
    if not clips:
        warnings.append("Nenhum clipe válido pôde ser lido nesta pasta.")
    return clips, warnings


def cache_key(path: Path, width: int, height: int, fps: int) -> str:
    stat = path.stat()
    payload = (
        f"{path.resolve()}|{stat.st_mtime_ns}|{stat.st_size}|"
        f"{width}x{height}|{fps}|yuv420p|h264|v3"
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def cached_clip_path(cache_dir: Path, path: Path, width: int, height: int, fps: int) -> Path:
    return cache_dir / f"{cache_key(path, width, height, fps)}.mp4"


def _scale_crop_filter(width: int, height: int, fps: int) -> str:
    return (
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={width}:{height},"
        f"fps={fps},"
        "format=yuv420p,"
        "setsar=1"
    )


def normalize_clip(
    source: Path,
    cache_dir: Path,
    width: int,
    height: int,
    fps: int,
) -> Path:
    """Gera (ou reutiliza) uma versão 16:9, FPS fixo, sem áudio, em cache."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    destination = cached_clip_path(cache_dir, source, width, height, fps)
    if destination.exists() and destination.stat().st_size > 0:
        try:
            probe_video(destination)
            return destination
        except MediaError:
            destination.unlink(missing_ok=True)

    ffmpeg = which_tool("ffmpeg")
    if not ffmpeg:
        raise MediaError("ffmpeg não encontrado. Instale o FFmpeg e reinicie o aplicativo.")

    tmp_path = destination.with_suffix(".tmp.mp4")
    tmp_path.unlink(missing_ok=True)
    command = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-i",
        str(source),
        "-an",
        "-vf",
        _scale_crop_filter(width, height, fps),
        *video_encode_args(final=False),
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(fps),
        *fps_mode_args(),
        "-movflags",
        "+faststart",
        str(tmp_path),
    ]
    result = _run(command)
    if result.returncode != 0 or not tmp_path.exists() or tmp_path.stat().st_size == 0:
        tmp_path.unlink(missing_ok=True)
        if preferred_encoder() == "h264_nvenc":
            fallback = [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-i",
                str(source),
                "-an",
                "-vf",
                _scale_crop_filter(width, height, fps),
                *video_encode_args(final=False, encoder="libx264"),
                "-pix_fmt",
                "yuv420p",
                "-r",
                str(fps),
                *fps_mode_args(),
                "-movflags",
                "+faststart",
                str(tmp_path),
            ]
            result = _run(fallback)
        if result.returncode != 0 or not tmp_path.exists() or tmp_path.stat().st_size == 0:
            tmp_path.unlink(missing_ok=True)
            detail = (result.stderr or "falha ao normalizar").strip().splitlines()
            raise MediaError(detail[-1] if detail else "falha ao normalizar")
    tmp_path.replace(destination)
    probe_video(destination)
    return destination


def prepare_background_clips(
    clips: Iterable[ClipInfo],
    cache_dir: Path,
    width: int,
    height: int,
    fps: int,
    progress: ProgressCallback | None = None,
) -> tuple[list[ClipInfo], list[str]]:
    """Normaliza os clipes válidos e devolve avisos dos que falharem."""
    ready_map: dict[int, ClipInfo] = {}
    warnings: list[str] = []
    items = list(clips)
    total = max(len(items), 1)
    workers = 2 if len(items) > 1 else 1

    def _prepare_one(clip: ClipInfo) -> ClipInfo:
        cache_path = normalize_clip(clip.path, cache_dir, width, height, fps)
        cached = probe_video(cache_path)
        return ClipInfo(
            path=clip.path,
            duration=cached.duration,
            width=cached.width,
            height=cached.height,
            fps=cached.fps or float(fps),
            cache_path=cache_path,
        )

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_prepare_one, clip): index for index, clip in enumerate(items)}
        for future in as_completed(futures):
            index = futures[future]
            clip = items[index]
            done += 1
            if progress:
                progress(
                    "preparando",
                    done / total,
                    f"Preparando clipes ({done}/{len(items)}): {clip.name}",
                )
            try:
                ready_map[index] = future.result()
            except (MediaError, OSError) as exc:
                warnings.append(f"Clipe pulado ({clip.name}): {exc}")
    ready = [ready_map[index] for index in range(len(items)) if index in ready_map]
    if progress:
        progress("preparando", 1.0, "Clipes preparados.")
    return ready, warnings


def find_font() -> Path | None:
    candidates = [
        Path(r"C:\Windows\Fonts\pala.ttf"),  # Palatino Linotype
        Path(r"C:\Windows\Fonts\georgia.ttf"),
        Path(r"C:\Windows\Fonts\constan.ttf"),
        Path(r"C:\Windows\Fonts\GARA.TTF"),
        Path(r"C:\Windows\Fonts\cambria.ttc"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"),
        Path("/System/Library/Fonts/Supplemental/Georgia.ttf"),
        Path("/System/Library/Fonts/Supplemental/Palatino.ttc"),
        Path(r"C:\Windows\Fonts\segoeui.ttf"),
        Path(r"C:\Windows\Fonts\arial.ttf"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None

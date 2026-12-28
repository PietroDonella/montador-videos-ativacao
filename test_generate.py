"""Teste simples: gera um vídeo curto com 3 clipes sintéticos e confere o resultado."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from clips import (
    MediaError,
    inspect_background_folder,
    prepare_background_clips,
    probe_audio_duration,
    probe_json,
    probe_video,
    which_tool,
)
from renderer import RenderSettings, cleanup_work_dir, make_work_dir, render_video
from timeline import build_timeline, timeline_duration

ROOT = Path(__file__).resolve().parent
TEST_DIR = ROOT / "temp" / "teste_geracao"
FUNDOS = TEST_DIR / "fundos"
CACHE = TEST_DIR / "cache"
SAIDA = TEST_DIR / "saida"


def run(command: list[str]) -> None:
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr or result.stdout or "comando falhou")


def make_clip(path: Path, source: str, duration: float, size: str, fps: int) -> None:
    ffmpeg = which_tool("ffmpeg")
    assert ffmpeg
    run(
        [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-f",
            "lavfi",
            "-i",
            f"{source}=size={size}:rate={fps}:duration={duration}",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            str(path),
        ]
    )


def make_audio(path: Path, duration: float) -> None:
    ffmpeg = which_tool("ffmpeg")
    assert ffmpeg
    run(
        [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=48000:duration={duration}",
            str(path),
        ]
    )


def probe_streams(path: Path) -> dict:
    data = probe_json(path)
    video = next(stream for stream in data["streams"] if stream.get("codec_type") == "video")
    audio = next(stream for stream in data["streams"] if stream.get("codec_type") == "audio")
    duration = float((data.get("format") or {}).get("duration") or 0)
    return {
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "vcodec": video.get("codec_name"),
        "acodec": audio.get("codec_name"),
        "duration": duration,
        "fps": video.get("avg_frame_rate"),
    }


def main() -> int:
    ffmpeg = which_tool("ffmpeg")
    ffprobe = which_tool("ffprobe")
    if not ffmpeg or not ffprobe:
        print("FFmpeg/ffprobe não encontrados.")
        return 1

    if TEST_DIR.exists():
        shutil.rmtree(TEST_DIR, ignore_errors=True)
    FUNDOS.mkdir(parents=True)
    CACHE.mkdir(parents=True)
    SAIDA.mkdir(parents=True)

    print("Criando 3 clipes de teste e um áudio de 30 segundos...")
    make_clip(FUNDOS / "clip_a.mp4", "testsrc", 8, "1280x720", 30)
    make_clip(FUNDOS / "clip_b.mp4", "testsrc2", 11, "640x480", 24)
    make_clip(FUNDOS / "clip_c.mp4", "smptebars", 9, "1920x1080", 25)
    (FUNDOS / "corrompido.mp4").write_bytes(b"isto nao e um video")
    audio_path = TEST_DIR / "ativacao_teste.wav"
    make_audio(audio_path, 30)

    clips, avisos = inspect_background_folder(FUNDOS)
    assert len(clips) == 3, f"esperava 3 clipes válidos, veio {len(clips)}"
    assert any("corrompido.mp4" in aviso for aviso in avisos), avisos

    print("Normalizando clipes (cache)...")
    prontos, avisos_prep = prepare_background_clips(clips, CACHE, 1280, 720, 30)
    assert len(prontos) == 3, avisos_prep
    for clip in prontos:
        assert clip.cache_path and clip.cache_path.exists()
        info = probe_video(clip.cache_path)
        assert info.width == 1280 and info.height == 720

    print("Montando timeline...")
    audio_duration = probe_audio_duration(audio_path)
    timeline = build_timeline(
        prontos,
        target_duration=audio_duration,
        transition=2.0,
        random_order=True,
        no_repeat_consecutive=True,
        seed=7,
    )
    fitted = timeline_duration(timeline.clips, timeline.transition)
    assert abs(fitted - audio_duration) < 0.08, (fitted, audio_duration)
    for left, right in zip(timeline.clips, timeline.clips[1:]):
        assert left.name != right.name, "o mesmo clipe apareceu duas vezes seguidas"

    print("Renderizando vídeo de 30 segundos...")
    work_dir = make_work_dir(TEST_DIR / "work")
    try:
        settings = RenderSettings(
            width=1280,
            height=720,
            fps=30,
            fade_out=2.0,
            title="Teste de ativação",
            output_dir=SAIDA,
            output_name="teste_30s.mp4",
        )
        result = render_video(timeline, audio_path, settings, work_dir)
    finally:
        cleanup_work_dir(work_dir)

    info = probe_streams(result.output_path)
    print(json.dumps(info, indent=2, ensure_ascii=False))

    errors: list[str] = []
    if info["width"] != 1280 or info["height"] != 720:
        errors.append(f"resolução inesperada: {info['width']}x{info['height']}")
    if info["vcodec"] != "h264":
        errors.append(f"codec de vídeo inesperado: {info['vcodec']}")
    if info["acodec"] != "aac":
        errors.append(f"codec de áudio inesperado: {info['acodec']}")
    if abs(info["duration"] - 30.0) > 0.35:
        errors.append(f"duração fora da sincronia: {info['duration']:.3f}s (esperado 30s)")

    # Segunda preparação deve reutilizar o cache.
    prontos2, _ = prepare_background_clips(clips, CACHE, 1280, 720, 30)
    cached_files = list(CACHE.glob("*.mp4"))
    if len(prontos2) != 3 or len(cached_files) < 3:
        errors.append("o cache dos clipes normalizados não foi reutilizado corretamente")

    if errors:
        print("FALHOU:")
        for error in errors:
            print(" -", error)
        return 1

    print(f"OK: vídeo gerado em {result.output_path}")
    print(f"Duração final: {info['duration']:.3f}s | clipes na sequência: {len(timeline.clips)}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (AssertionError, MediaError, RuntimeError) as exc:
        print("FALHOU:", exc)
        sys.exit(1)

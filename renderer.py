"""Exportação final do vídeo com áudio da ativação."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from clips import (
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    MediaError,
    ProgressCallback,
    filter_complex_file_args,
    find_font,
    format_duration,
    fps_mode_args,
    preferred_encoder,
    probe_audio_duration,
    probe_video,
    video_encode_args,
    which_tool,
)
from timeline import Timeline, TimelineClip


@dataclass
class RenderSettings:
    width: int = 1920
    height: int = 1080
    fps: int = 30
    fade_out: float = 2.0
    title: str = ""
    title_seconds: float = 6.0
    intro_enabled: bool = False
    intro_path: Path | None = None
    intro_text: str = ""
    intro_align: str = "middle_center"
    intro_duration: float = 5.0
    outro_enabled: bool = False
    outro_path: Path | None = None
    outro_text: str = ""
    outro_duration: float = 8.0
    music_path: Path | None = None
    music_volume: float = 0.08
    output_dir: Path | None = None
    output_name: str | None = None


@dataclass
class RenderResult:
    output_path: Path
    duration: float
    warnings: list[str]


def render_video(
    timeline: Timeline,
    audio_path: Path,
    settings: RenderSettings,
    work_dir: Path,
    progress: ProgressCallback | None = None,
) -> RenderResult:
    ffmpeg = which_tool("ffmpeg")
    if not ffmpeg:
        raise MediaError("ffmpeg não encontrado. Instale o FFmpeg e reinicie o aplicativo.")

    work_dir.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []
    audio_duration = probe_audio_duration(audio_path)

    intro_duration = settings.intro_duration if settings.intro_enabled else 0.0
    outro_duration = settings.outro_duration if settings.outro_enabled else 0.0
    if settings.intro_enabled and not settings.intro_path:
        raise MediaError("A intro está ativada, mas nenhum arquivo foi escolhido.")
    if settings.outro_enabled and not settings.outro_path:
        raise MediaError("A tela final está ativada, mas nenhum arquivo foi escolhido.")

    total_duration = intro_duration + audio_duration + outro_duration
    simple_export = not settings.intro_enabled and not settings.outro_enabled

    _report(progress, "sequencia", 0.05, "Montando sequência de clipes...")
    main_path = work_dir / "main.mp4"
    _render_main_sequence(
        ffmpeg,
        timeline,
        settings,
        work_dir,
        main_path,
        progress,
        apply_title=simple_export,
        apply_fade=simple_export,
        fade_duration=total_duration,
    )

    titled = work_dir / "video_final.mp4"
    if simple_export:
        titled = main_path
    else:
        parts: list[Path] = []
        if settings.intro_enabled and settings.intro_path:
            _report(progress, "sequencia", 0.55, "Preparando a intro...")
            intro_path = work_dir / "intro.mp4"
            _render_card(
                ffmpeg,
                settings.intro_path,
                intro_path,
                settings,
                duration=intro_duration,
                text=settings.intro_text,
                fade_in=0.6,
                fade_out=0.6,
                align=settings.intro_align,
            )
            parts.append(intro_path)
        parts.append(main_path)
        if settings.outro_enabled and settings.outro_path:
            _report(progress, "sequencia", 0.62, "Preparando a tela final...")
            outro_path = work_dir / "outro.mp4"
            _render_card(
                ffmpeg,
                settings.outro_path,
                outro_path,
                settings,
                duration=outro_duration,
                text=settings.outro_text,
                fade_in=0.6,
                fade_out=0.8,
            )
            parts.append(outro_path)

        assembled = work_dir / "assembled.mp4"
        _concat_parts(ffmpeg, parts, assembled, work_dir)
        _report(progress, "sequencia", 0.7, "Aplicando título e fade final...")
        _apply_title_and_fade(
            ffmpeg,
            assembled,
            titled,
            settings,
            total_duration=total_duration,
            title_offset=intro_duration,
        )

    _report(progress, "audio", 0.78, "Juntando áudio...")
    audio_mix = work_dir / "mix.m4a"
    _build_audio_mix(
        ffmpeg,
        audio_path,
        audio_mix,
        settings,
        voice_duration=audio_duration,
        intro_duration=intro_duration,
        outro_duration=outro_duration,
        work_dir=work_dir,
        warnings=warnings,
    )

    output_dir = settings.output_dir or Path("saida")
    output_dir.mkdir(parents=True, exist_ok=True)
    output_name = settings.output_name or _default_output_name(audio_path)
    output_path = output_dir / output_name

    _report(progress, "exportando", 0.9, "Exportando o vídeo final...")
    _mux(ffmpeg, titled, audio_mix, output_path, total_duration)

    final_info = probe_video(output_path)
    _report(progress, "exportando", 1.0, "Vídeo pronto.")
    return RenderResult(output_path=output_path, duration=final_info.duration, warnings=warnings)


def _default_output_name(audio_path: Path) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in audio_path.stem).strip()
    stem = stem or "ativacao"
    return f"{stem}_{stamp}.mp4"


def _report(progress: ProgressCallback | None, stage: str, fraction: float, message: str) -> None:
    if progress:
        progress(stage, max(0.0, min(fraction, 1.0)), message)


def _link_or_copy(source: Path, destination: Path) -> None:
    destination.unlink(missing_ok=True)
    try:
        os.link(source, destination)
    except OSError:
        shutil.copy2(source, destination)


def _render_main_sequence(
    ffmpeg: str,
    timeline: Timeline,
    settings: RenderSettings,
    work_dir: Path,
    output_path: Path,
    progress: ProgressCallback | None,
    apply_title: bool = False,
    apply_fade: bool = False,
    fade_duration: float | None = None,
) -> None:
    if not timeline.clips:
        raise MediaError("A sequência de clipes está vazia.")

    local_names: list[str] = []
    for index, clip in enumerate(timeline.clips):
        name = f"clip_{index:03d}.mp4"
        _link_or_copy(Path(clip.cache_path), work_dir / name)
        local_names.append(name)

    filter_path = work_dir / "xfade_filter.txt"
    filter_path.write_text(
        _build_xfade_filter(
            timeline.clips,
            local_names,
            timeline.transition,
            settings,
            apply_title=apply_title,
            apply_fade=apply_fade,
            fade_duration=fade_duration or timeline.target_duration,
        ),
        encoding="utf-8",
    )

    def build_command(encoder: str | None = None) -> list[str]:
        return [
            ffmpeg,
            "-y",
            "-hide_banner",
            *filter_complex_file_args(filter_path.resolve()),
            "-map",
            "[vout]",
            "-an",
            *video_encode_args(final=True, encoder=encoder),
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(settings.fps),
            *fps_mode_args(),
            "-movflags",
            "+faststart",
            str(output_path.resolve()),
        ]

    _run_encode(
        build_command,
        duration_hint=timeline.target_duration,
        progress=progress,
        stage="sequencia",
        start_fraction=0.08,
        end_fraction=0.52,
        message="Montando sequência com transições...",
        cwd=work_dir,
    )


def _movie_source(name: str) -> str:
    escaped = name.replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
    return f"movie={escaped}"


def _build_xfade_filter(
    clips: list[TimelineClip],
    local_names: list[str],
    transition: float,
    settings: RenderSettings,
    apply_title: bool = False,
    apply_fade: bool = False,
    fade_duration: float = 0.0,
) -> str:
    lines: list[str] = []
    for index, clip in enumerate(clips):
        duration = max(clip.duration, 0.1)
        lines.append(
            f"{_movie_source(local_names[index])},trim=duration={duration:.3f},setpts=PTS-STARTPTS,"
            f"fps={settings.fps},format=yuv420p,setsar=1[v{index}]"
        )

    if len(clips) == 1:
        current = "v0"
    elif transition <= 0:
        joined = "".join(f"[v{index}]" for index in range(len(clips)))
        lines.append(f"{joined}concat=n={len(clips)}:v=1:a=0[base]")
        current = "base"
    else:
        current = "v0"
        timeline_dur = clips[0].duration
        for index in range(1, len(clips)):
            offset = max(timeline_dur - transition, 0.0)
            out = "base" if index == len(clips) - 1 else f"x{index}"
            lines.append(
                f"[{current}][v{index}]xfade=transition=fade:duration={transition:.3f}:"
                f"offset={offset:.3f}[{out}]"
            )
            timeline_dur = timeline_dur + clips[index].duration - transition
            current = out

    current = _append_title_and_fade(
        lines,
        current,
        settings,
        apply_title=apply_title,
        apply_fade=apply_fade,
        total_duration=fade_duration,
        title_offset=0.0,
    )
    if current != "vout":
        lines.append(f"[{current}]copy[vout]")
    return ";\n".join(lines)


def _append_title_and_fade(
    lines: list[str],
    current: str,
    settings: RenderSettings,
    apply_title: bool,
    apply_fade: bool,
    total_duration: float,
    title_offset: float,
) -> str:
    title = settings.title.strip() if apply_title else ""
    if title:
        hold = settings.title_seconds
        title_fade = min(1.0, hold / 3.0)
        dim_out_start = title_offset + max(hold - title_fade, title_fade)
        lines.append(
            f"color=c=black:s={settings.width}x{settings.height}:r={settings.fps}:d={title_offset + hold:.3f},"
            f"format=yuva420p,colorchannelmixer=aa=0.62,"
            f"fade=t=in:st={title_offset:.3f}:d={title_fade:.3f}:alpha=1,"
            f"fade=t=out:st={dim_out_start:.3f}:d={title_fade:.3f}:alpha=1[dim]"
        )
        lines.append(f"[{current}][dim]overlay=0:0:eof_action=pass[dimmed]")
        lines.append(
            f"[dimmed]{_drawtext_filter(title, settings, hold=hold, centered=True, start=title_offset)}[titled]"
        )
        current = "titled"
    if apply_fade:
        fade = min(settings.fade_out, max(total_duration / 4.0, 0.4))
        fade_start = max(total_duration - fade, 0.0)
        lines.append(f"[{current}]fade=t=out:st={fade_start:.3f}:d={fade:.3f}[vout]")
        return "vout"
    return current


def _render_card(
    ffmpeg: str,
    source: Path,
    output_path: Path,
    settings: RenderSettings,
    duration: float,
    text: str,
    fade_in: float,
    fade_out: float,
    align: str = "middle_center",
) -> None:
    suffix = source.suffix.lower()
    duration = max(duration, 1.0)
    scale = (
        f"scale={settings.width}:{settings.height}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={settings.width}:{settings.height},"
        f"fps={settings.fps},format=yuv420p,setsar=1"
    )
    filters = [scale]
    if text.strip():
        filters.append(
            _drawtext_filter(
                text.strip(),
                settings,
                hold=duration,
                centered=True,
                align=align,
            )
        )
    fade_out_start = max(duration - fade_out, 0.0)
    if fade_in > 0:
        filters.append(f"fade=t=in:st=0:d={fade_in:.2f}")
    if fade_out > 0:
        filters.append(f"fade=t=out:st={fade_out_start:.2f}:d={fade_out:.2f}")
    vf = ",".join(filters)

    command = [ffmpeg, "-y", "-hide_banner"]
    if suffix in IMAGE_EXTENSIONS:
        command.extend(["-loop", "1", "-i", str(source)])
    elif suffix in VIDEO_EXTENSIONS:
        command.extend(["-stream_loop", "-1", "-i", str(source)])
    else:
        raise MediaError(f"Formato não suportado para intro/tela final: {source.name}")
    command.extend(
        [
            "-t",
            f"{duration:.3f}",
            "-an",
            "-vf",
            vf,
            *video_encode_args(final=True),
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(settings.fps),
            *fps_mode_args(),
            str(output_path),
        ]
    )
    try:
        _run_ffmpeg(command, duration_hint=duration)
    except MediaError:
        if preferred_encoder() != "h264_nvenc":
            raise
        fallback = command[:]
        _replace_encoder(fallback, "libx264")
        _run_ffmpeg(fallback, duration_hint=duration)


def _concat_parts(ffmpeg: str, parts: list[Path], output_path: Path, work_dir: Path) -> None:
    list_file = work_dir / "concat.txt"
    lines = []
    for part in parts:
        escaped = str(part.resolve()).replace("\\", "/").replace("'", r"'\''")
        lines.append(f"file '{escaped}'")
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    copy_command = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(list_file),
        "-c",
        "copy",
        "-an",
        str(output_path),
    ]
    try:
        _run_ffmpeg(copy_command)
        probe_video(output_path)
        return
    except MediaError:
        output_path.unlink(missing_ok=True)

    command = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(list_file),
        *video_encode_args(final=True),
        "-pix_fmt",
        "yuv420p",
        "-an",
        str(output_path),
    ]
    _run_ffmpeg(command)


def _apply_title_and_fade(
    ffmpeg: str,
    source: Path,
    output_path: Path,
    settings: RenderSettings,
    total_duration: float,
    title_offset: float,
) -> None:
    title = settings.title.strip()
    fade = min(settings.fade_out, max(total_duration / 4.0, 0.4))
    fade_start = max(total_duration - fade, 0.0)
    command = [ffmpeg, "-y", "-hide_banner", "-i", str(source)]
    if title:
        hold = settings.title_seconds
        title_fade = min(1.0, hold / 3.0)
        dim_out_start = title_offset + max(hold - title_fade, title_fade)
        command.extend(
            [
                "-f",
                "lavfi",
                "-i",
                (
                    f"color=c=black:s={settings.width}x{settings.height}:"
                    f"r={settings.fps}:d={title_offset + hold:.3f}"
                ),
            ]
        )
        filter_complex = (
            f"[1:v]format=yuva420p,colorchannelmixer=aa=0.62,"
            f"fade=t=in:st={title_offset:.3f}:d={title_fade:.3f}:alpha=1,"
            f"fade=t=out:st={dim_out_start:.3f}:d={title_fade:.3f}:alpha=1[dim];"
            f"[0:v][dim]overlay=0:0:eof_action=pass[dimmed];"
            f"[dimmed]{_drawtext_filter(title, settings, hold=hold, centered=True, start=title_offset)},"
            f"fade=t=out:st={fade_start:.3f}:d={fade:.3f}[vout]"
        )
        command.extend(["-filter_complex", filter_complex, "-map", "[vout]"])
    else:
        command.extend(["-vf", f"fade=t=out:st={fade_start:.3f}:d={fade:.3f}"])
    command.extend(
        [
            "-an",
            *video_encode_args(final=True),
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(settings.fps),
            *fps_mode_args(),
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )
    try:
        _run_ffmpeg(command, duration_hint=total_duration)
    except MediaError:
        if preferred_encoder() != "h264_nvenc":
            raise
        fallback = command[:]
        _replace_encoder(fallback, "libx264")
        _run_ffmpeg(fallback, duration_hint=total_duration)


TEXT_ALIGNMENTS = {
    "top_left": ("w*0.06", "h*0.08"),
    "top_center": ("(w-text_w)/2", "h*0.08"),
    "top_right": ("w-text_w-w*0.06", "h*0.08"),
    "middle_left": ("w*0.06", "(h-text_h)/2"),
    "middle_center": ("(w-text_w)/2", "(h-text_h)/2"),
    "middle_right": ("w-text_w-w*0.06", "(h-text_h)/2"),
    "bottom_left": ("w*0.06", "h-text_h-h*0.08"),
    "bottom_center": ("(w-text_w)/2", "h-text_h-h*0.08"),
    "bottom_right": ("w-text_w-w*0.06", "h-text_h-h*0.08"),
}


def _drawtext_filter(
    text: str,
    settings: RenderSettings,
    hold: float,
    centered: bool,
    start: float = 0.0,
    align: str = "middle_center",
) -> str:
    font = find_font()
    font_part = ""
    if font:
        font_escaped = str(font).replace("\\", "/").replace(":", r"\:")
        font_part = f"fontfile='{font_escaped}':"
    escaped = _escape_drawtext(text)
    fade = min(1.0, hold / 3.0)
    appear_end = start + fade
    disappear_start = start + max(hold - fade, fade)
    end = start + hold
    alpha = (
        f"if(lt(t,{start:.2f}),0,"
        f"if(lt(t,{appear_end:.2f}),(t-{start:.2f})/{fade:.2f},"
        f"if(lt(t,{disappear_start:.2f}),1,"
        f"if(lt(t,{end:.2f}),({end:.2f}-t)/{fade:.2f},0))))"
    )
    fontsize = 72 if settings.height >= 1080 else 54
    x, y = TEXT_ALIGNMENTS.get(align, TEXT_ALIGNMENTS["middle_center"])
    if not centered:
        x, y = TEXT_ALIGNMENTS["middle_center"]
    return (
        f"drawtext={font_part}text='{escaped}':fontsize={fontsize}:"
        f"fontcolor=white:borderw=2:bordercolor=black@0.55:"
        f"x={x}:y={y}:"
        f"alpha='{alpha}'"
    )


def _escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", r"\\")
        .replace(":", r"\:")
        .replace("'", r"\'")
        .replace("%", r"\%")
    )


def _build_audio_mix(
    ffmpeg: str,
    audio_path: Path,
    output_path: Path,
    settings: RenderSettings,
    voice_duration: float,
    intro_duration: float,
    outro_duration: float,
    work_dir: Path,
    warnings: list[str],
) -> None:
    voice_wav = work_dir / "voice.wav"
    _convert_audio(ffmpeg, audio_path, voice_wav)
    normalized = work_dir / "voice_norm.wav"
    _loudnorm(ffmpeg, voice_wav, normalized, warnings)

    mixed = work_dir / "voice_mix.wav"
    if settings.music_path:
        try:
            _mix_music(
                ffmpeg,
                normalized,
                settings.music_path,
                mixed,
                voice_duration,
                settings.music_volume,
            )
        except MediaError as exc:
            warnings.append(f"Música de fundo ignorada: {exc}")
            shutil.copy2(normalized, mixed)
    else:
        shutil.copy2(normalized, mixed)

    total = intro_duration + voice_duration + outro_duration
    fade = min(settings.fade_out, max(total / 4.0, 0.4))
    fade_start = max(total - fade, 0.0)
    delay_ms = int(round(intro_duration * 1000))
    filters = []
    if delay_ms > 0:
        filters.append(f"adelay={delay_ms}|{delay_ms}")
    filters.append(f"apad=whole_dur={total:.3f}")
    filters.append(f"atrim=0:{total:.3f}")
    filters.append("asetpts=PTS-STARTPTS")
    filters.append(f"afade=t=out:st={fade_start:.3f}:d={fade:.3f}")
    command = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-i",
        str(mixed),
        "-af",
        ",".join(filters),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-ac",
        "2",
        str(output_path),
    ]
    _run_ffmpeg(command, duration_hint=total)


def _convert_audio(ffmpeg: str, source: Path, destination: Path) -> None:
    command = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-i",
        str(source),
        "-ac",
        "2",
        "-ar",
        "48000",
        str(destination),
    ]
    _run_ffmpeg(command)


def _loudnorm(ffmpeg: str, source: Path, destination: Path, warnings: list[str]) -> None:
    measure = [
        ffmpeg,
        "-hide_banner",
        "-i",
        str(source),
        "-af",
        "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
        "-f",
        "null",
        "-",
    ]
    result = subprocess.run(
        measure,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    stats = _parse_loudnorm_stats(result.stderr or "")
    if stats:
        filt = (
            "loudnorm=I=-14:TP=-1.5:LRA=11:"
            f"measured_I={stats['input_i']}:"
            f"measured_TP={stats['input_tp']}:"
            f"measured_LRA={stats['input_lra']}:"
            f"measured_thresh={stats['input_thresh']}:"
            f"offset={stats['target_offset']}:"
            "linear=true:print_format=summary"
        )
    else:
        warnings.append("Não foi possível medir o loudness; aplicando normalização simples.")
        filt = "loudnorm=I=-14:TP=-1.5:LRA=11"
    command = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-i",
        str(source),
        "-af",
        filt,
        "-ar",
        "48000",
        "-ac",
        "2",
        str(destination),
    ]
    try:
        _run_ffmpeg(command)
    except MediaError:
        warnings.append("A normalização de volume falhou; o áudio original será usado.")
        shutil.copy2(source, destination)


def _parse_loudnorm_stats(stderr: str) -> dict[str, str] | None:
    start = stderr.rfind("{")
    end = stderr.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(stderr[start : end + 1])
    except json.JSONDecodeError:
        return None
    needed = ["input_i", "input_tp", "input_lra", "input_thresh", "target_offset"]
    if not all(key in data for key in needed):
        return None
    cleaned = {}
    for key in needed:
        value = str(data[key])
        if value.lower() in {"-inf", "inf", "nan"}:
            return None
        cleaned[key] = value
    return cleaned


def _mix_music(
    ffmpeg: str,
    voice: Path,
    music: Path,
    destination: Path,
    duration: float,
    volume: float,
) -> None:
    volume = max(0.0, min(volume, 1.0))
    command = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-i",
        str(voice),
        "-stream_loop",
        "-1",
        "-i",
        str(music),
        "-filter_complex",
        (
            f"[1:a]volume={volume:.3f},aresample=48000,"
            "aformat=sample_fmts=fltp:channel_layouts=stereo[music];"
            "[0:a]aformat=sample_fmts=fltp:channel_layouts=stereo[voice];"
            "[voice][music]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[mix]"
        ),
        "-map",
        "[mix]",
        "-t",
        f"{duration:.3f}",
        "-ar",
        "48000",
        "-ac",
        "2",
        str(destination),
    ]
    _run_ffmpeg(command, duration_hint=duration)


def _mux(
    ffmpeg: str,
    video: Path,
    audio: Path,
    output: Path,
    total_duration: float,
) -> None:
    tmp = output.with_suffix(".tmp.mp4")
    command = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-i",
        str(video),
        "-i",
        str(audio),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-t",
        f"{total_duration:.3f}",
        "-movflags",
        "+faststart",
        str(tmp),
    ]
    _run_ffmpeg(command, duration_hint=total_duration)
    tmp.replace(output)


def _replace_encoder(command: list[str], encoder: str) -> None:
    args = video_encode_args(final=True, encoder=encoder)
    for index, value in enumerate(command):
        if value == "-c:v" and index + 1 < len(command):
            end = index + 1
            while end < len(command) and not command[end].startswith("-"):
                end += 1
            command[index:end] = args
            return
    raise MediaError("não foi possível trocar o encoder de vídeo")


def _run_encode(
    build_command,
    duration_hint: float | None = None,
    progress: ProgressCallback | None = None,
    stage: str = "exportando",
    start_fraction: float = 0.0,
    end_fraction: float = 1.0,
    message: str = "",
    cwd: Path | None = None,
) -> None:
    try:
        _run_ffmpeg(
            build_command(),
            duration_hint=duration_hint,
            progress=progress,
            stage=stage,
            start_fraction=start_fraction,
            end_fraction=end_fraction,
            message=message,
            cwd=cwd,
        )
    except MediaError:
        if preferred_encoder() != "h264_nvenc":
            raise
        _run_ffmpeg(
            build_command("libx264"),
            duration_hint=duration_hint,
            progress=progress,
            stage=stage,
            start_fraction=start_fraction,
            end_fraction=end_fraction,
            message=message,
            cwd=cwd,
        )


def _run_ffmpeg(
    command: list[str],
    duration_hint: float | None = None,
    progress: ProgressCallback | None = None,
    stage: str = "exportando",
    start_fraction: float = 0.0,
    end_fraction: float = 1.0,
    message: str = "",
    cwd: Path | None = None,
) -> None:
    progress_command = command[:-1] + ["-progress", "pipe:1", "-nostats", command[-1]]
    process = subprocess.Popen(
        progress_command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(cwd) if cwd else None,
    )
    assert process.stdout is not None
    assert process.stderr is not None
    stderr_chunks: list[str] = []

    def _drain_stderr() -> None:
        stderr_chunks.append(process.stderr.read() if process.stderr else "")

    worker = threading.Thread(target=_drain_stderr, daemon=True)
    worker.start()

    last_report = -1.0
    for line in process.stdout:
        line = line.strip()
        if not line.startswith("out_time_ms=") and not line.startswith("out_time_us="):
            continue
        raw = line.split("=", 1)[1]
        if raw in {"N/A", ""}:
            continue
        try:
            micros = float(raw)
        except ValueError:
            continue
        seconds = micros / 1_000_000.0
        if duration_hint and duration_hint > 0 and progress:
            local = max(0.0, min(seconds / duration_hint, 1.0))
            fraction = start_fraction + (end_fraction - start_fraction) * local
            if fraction - last_report >= 0.01:
                label = message or "Processando..."
                progress(stage, fraction, f"{label} {format_duration(seconds)}")
                last_report = fraction

    return_code = process.wait()
    worker.join(timeout=5)
    stderr = "".join(stderr_chunks)
    if return_code != 0:
        detail = stderr.strip().splitlines()
        tail = " | ".join(detail[-8:]) if detail else "erro desconhecido no ffmpeg"
        raise MediaError(tail)


def make_work_dir(base: Path) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="job_", dir=str(base)))


def cleanup_work_dir(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)

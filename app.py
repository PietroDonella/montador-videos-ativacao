"""Interface web local para montar vídeos longos de ativação."""

from __future__ import annotations

import array
import io
import math
import os
import shutil
import time
import wave
from pathlib import Path

import streamlit as st

from clips import (
    AUDIO_EXTENSIONS,
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    MediaError,
    ffmpeg_available,
    format_duration,
    inspect_background_folder,
    prepare_background_clips,
    probe_audio_duration,
)
from renderer import RenderSettings, cleanup_work_dir, make_work_dir, render_video
from timeline import build_timeline, describe_timeline

APP_DIR = Path(__file__).resolve().parent
FUNDOS_DIR = APP_DIR / "fundos"
SAIDA_DIR = APP_DIR / "saida"
CACHE_DIR = APP_DIR / "cache"
TEMP_DIR = APP_DIR / "temp"
UPLOAD_DIR = TEMP_DIR / "uploads"

for folder in (FUNDOS_DIR, SAIDA_DIR, CACHE_DIR, TEMP_DIR, UPLOAD_DIR):
    folder.mkdir(parents=True, exist_ok=True)


def _save_upload(uploaded, destination_dir: Path, key: str = "arquivo") -> Path:
    destination_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(uploaded.name).suffix.lower()
    target = destination_dir / f"{key}{suffix}"
    data = uploaded.getbuffer()
    if target.exists() and target.stat().st_size == len(data):
        return target
    with target.open("wb") as handle:
        handle.write(data)
    return target


def _cleanup_stale_jobs(max_age_hours: float = 6.0) -> None:
    if not TEMP_DIR.exists():
        return
    cutoff = time.time() - max_age_hours * 3600
    for path in TEMP_DIR.glob("job_*"):
        try:
            if path.is_dir() and path.stat().st_mtime < cutoff:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            continue


_cleanup_stale_jobs()


def _resolve_folder(raw: str) -> Path:
    text = (raw or "").strip().strip('"')
    if not text:
        return FUNDOS_DIR
    path = Path(text)
    if not path.is_absolute():
        path = (APP_DIR / path).resolve()
    return path


def _open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    os.startfile(str(path))  # type: ignore[attr-defined]


def _soft_bell_wav() -> bytes:
    """Gera um sino curto e suave, sem arquivo externo."""
    sample_rate = 44100
    duration = 1.8
    total = int(sample_rate * duration)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        frames = array.array("h")
        for index in range(total):
            t = index / sample_rate
            attack = min(1.0, t / 0.015)
            envelope = attack * math.exp(-2.15 * t)
            sample = (
                0.58 * math.sin(2 * math.pi * 784.0 * t)
                + 0.22 * math.sin(2 * math.pi * 1174.7 * t)
                + 0.12 * math.sin(2 * math.pi * 1568.0 * t)
                + 0.08 * math.sin(2 * math.pi * 2093.0 * t)
            )
            value = int(max(-1.0, min(1.0, sample * envelope * 0.11)) * 32767)
            frames.append(value)
        wav.writeframes(frames.tobytes())
    return buffer.getvalue()


def _play_completion_bell() -> None:
    st.markdown(
        """
        <style>
        audio[data-testid="stAudio"],
        div[data-testid="stElementContainer"]:has(audio[data-testid="stAudio"]) {
            display: none !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    st.audio(_soft_bell_wav(), format="audio/wav", autoplay=True)


def main() -> None:
    st.set_page_config(
        page_title="Montador de vídeos de ativação",
        page_icon="🎬",
        layout="wide",
    )
    st.title("Montador de vídeos de ativação")
    st.caption(
        "Junta o áudio da ativação com clipes de paisagem e gera um vídeo 16:9 pronto para o YouTube."
    )
    st.info(
        "Como usar: 1) envie o áudio  2) coloque os vídeos de paisagem na pasta fundos  "
        "3) clique em Gerar vídeo. Na primeira vez, a preparação dos clipes pode demorar um pouco."
    )

    ok, detail = ffmpeg_available()
    if not ok:
        st.error(
            "O FFmpeg não foi encontrado neste computador. "
            "Instale o FFmpeg, feche esta janela e abra o aplicativo de novo. "
            f"Detalhe: {detail}."
        )
        st.stop()

    if "fundos_lista" not in st.session_state:
        st.session_state.fundos_lista = None
        st.session_state.fundos_avisos = []
    if "resultado" not in st.session_state:
        st.session_state.resultado = None
    if "tocar_sino" not in st.session_state:
        st.session_state.tocar_sino = False

    st.header("1. Áudio da ativação")
    audio_file = st.file_uploader(
        "Envie o áudio (.ogg, .mp3, .wav ou .m4a)",
        type=[ext.lstrip(".") for ext in sorted(AUDIO_EXTENSIONS)],
    )
    audio_path: Path | None = None
    audio_duration = 0.0
    if audio_file is not None:
        try:
            audio_path = _save_upload(audio_file, UPLOAD_DIR, "ativacao")
            audio_duration = probe_audio_duration(audio_path)
            st.success(
                f"Áudio carregado: **{audio_file.name}** — duração total **{format_duration(audio_duration)}** "
                f"({audio_duration:.1f} segundos)."
            )
        except (MediaError, OSError) as exc:
            st.error(f"Não foi possível ler este áudio: {exc}")
            audio_path = None

    st.header("2. Pasta dos vídeos de fundo")
    pasta = st.text_input(
        "Caminho da pasta com os clipes de paisagem",
        value=str(FUNDOS_DIR),
        help="Coloque os arquivos .mp4, .mov, .mkv ou .webm nesta pasta.",
    )
    pasta_path = _resolve_folder(pasta)

    col_a, col_b = st.columns([1, 2])
    with col_a:
        ver_fundos = st.button("Ver fundos disponíveis", use_container_width=True)
    with col_b:
        st.write(f"Pasta atual: `{pasta_path}`")

    if ver_fundos:
        clips, avisos = inspect_background_folder(pasta_path)
        st.session_state.fundos_lista = clips
        st.session_state.fundos_avisos = avisos

    if st.session_state.fundos_avisos:
        for aviso in st.session_state.fundos_avisos:
            st.warning(aviso)

    if st.session_state.fundos_lista:
        rows = [
            {
                "Arquivo": clip.name,
                "Duração": clip.duration_label,
                "Resolução": clip.resolution_label,
                "FPS": f"{clip.fps:.2f}" if clip.fps else "—",
            }
            for clip in st.session_state.fundos_lista
        ]
        st.dataframe(rows, use_container_width=True, hide_index=True)
        st.caption(f"{len(rows)} clipe(s) válido(s) encontrado(s).")
    elif st.session_state.fundos_lista == [] and not st.session_state.fundos_avisos:
        st.info("Clique em **Ver fundos disponíveis** para listar os clipes da pasta.")

    st.header("3. Configurações")
    with st.expander("Ajustes opcionais (os padrões já funcionam bem)", expanded=True):
        c1, c2, c3 = st.columns(3)
        with c1:
            transition = st.number_input(
                "Duração da transição suave (segundos)",
                min_value=0.0,
                max_value=8.0,
                value=2.0,
                step=0.5,
                help="Transição tipo dissolve/crossfade entre um clipe e o próximo.",
            )
            resolucao = st.selectbox(
                "Resolução de saída",
                options=["1920x1080", "1280x720"],
                index=0,
            )
        with c2:
            ordem_aleatoria = st.checkbox("Ordem aleatória dos clipes", value=True)
            nao_repetir = st.checkbox("Não repetir clipe em sequência", value=True)
        with c3:
            titulo = st.text_input(
                "Título no início (opcional)",
                placeholder="Ex.: Ativação da prosperidade",
                help="Aparece no centro da tela, com o fundo escurecido, e some com fade.",
            )

        st.markdown("**Intro e tela final**")
        i1, i2 = st.columns(2)
        with i1:
            usar_intro = st.checkbox("Incluir intro curta", value=False)
            intro_file = None
            intro_texto = ""
            intro_alinhamento = "middle_center"
            intro_duracao = 5.0
            if usar_intro:
                intro_file = st.file_uploader(
                    "Imagem ou clipe da intro",
                    type=[ext.lstrip(".") for ext in sorted(IMAGE_EXTENSIONS | VIDEO_EXTENSIONS)],
                    key="intro_upload",
                )
                intro_texto = st.text_input("Texto da intro (opcional)", placeholder="Nome do canal")
                intro_alinhamento = st.selectbox(
                    "Alinhamento do texto da intro",
                    options=[
                        "top_left",
                        "top_center",
                        "top_right",
                        "middle_left",
                        "middle_center",
                        "middle_right",
                        "bottom_left",
                        "bottom_center",
                        "bottom_right",
                    ],
                    index=4,
                    format_func=lambda value: {
                        "top_left": "Em cima, à esquerda",
                        "top_center": "Em cima, no meio",
                        "top_right": "Em cima, à direita",
                        "middle_left": "No meio, à esquerda",
                        "middle_center": "No meio, no meio",
                        "middle_right": "No meio, à direita",
                        "bottom_left": "Embaixo, à esquerda",
                        "bottom_center": "Embaixo, no meio",
                        "bottom_right": "Embaixo, à direita",
                    }[value],
                )
                intro_duracao = st.number_input(
                    "Duração da intro (segundos)",
                    min_value=2.0,
                    max_value=20.0,
                    value=5.0,
                    step=1.0,
                )
        with i2:
            usar_outro = st.checkbox("Incluir tela final", value=False)
            outro_file = None
            outro_texto = ""
            outro_duracao = 8.0
            if usar_outro:
                outro_file = st.file_uploader(
                    "Imagem ou clipe da tela final",
                    type=[ext.lstrip(".") for ext in sorted(IMAGE_EXTENSIONS | VIDEO_EXTENSIONS)],
                    key="outro_upload",
                )
                outro_texto = st.text_input(
                    "Texto da tela final (opcional)",
                    placeholder="Nome do canal",
                )
                outro_duracao = st.number_input(
                    "Duração da tela final (segundos)",
                    min_value=3.0,
                    max_value=30.0,
                    value=8.0,
                    step=1.0,
                )

        st.markdown("**Música de fundo (opcional)**")
        usar_musica = st.checkbox("Misturar uma música bem baixinha sob a voz", value=False)
        musica_file = None
        musica_volume = 0.08
        if usar_musica:
            musica_file = st.file_uploader(
                "Arquivo da música (.ogg, .mp3, .wav ou .m4a)",
                type=[ext.lstrip(".") for ext in sorted(AUDIO_EXTENSIONS)],
                key="musica_upload",
            )
            musica_volume = st.slider(
                "Volume da música",
                min_value=0.01,
                max_value=0.30,
                value=0.08,
                step=0.01,
                help="Valores baixos mantêm a voz da ativação em primeiro plano.",
            )

    st.header("4. Gerar vídeo")
    gerar = st.button("Gerar vídeo", type="primary", use_container_width=True)

    if gerar:
        _gerar_video(
            audio_path=audio_path,
            audio_duration=audio_duration,
            pasta_path=pasta_path,
            transition=float(transition),
            resolucao=resolucao,
            ordem_aleatoria=ordem_aleatoria,
            nao_repetir=nao_repetir,
            titulo=titulo,
            usar_intro=usar_intro,
            intro_file=intro_file,
            intro_texto=intro_texto,
            intro_alinhamento=intro_alinhamento,
            intro_duracao=float(intro_duracao),
            usar_outro=usar_outro,
            outro_file=outro_file,
            outro_texto=outro_texto,
            outro_duracao=float(outro_duracao),
            usar_musica=usar_musica,
            musica_file=musica_file,
            musica_volume=float(musica_volume),
        )

    resultado = st.session_state.resultado
    if resultado:
        if st.session_state.tocar_sino:
            _play_completion_bell()
            st.session_state.tocar_sino = False
        st.success(
            f"Vídeo gerado com sucesso: **{resultado['nome']}** "
            f"({format_duration(resultado['duracao'])})."
        )
        for aviso in resultado.get("avisos") or []:
            st.warning(aviso)
        video_path = Path(resultado["caminho"])
        if video_path.exists():
            st.video(str(video_path))
            tamanho_mb = video_path.stat().st_size / (1024 * 1024)
            if tamanho_mb <= 180:
                cache_key = f"{video_path}:{video_path.stat().st_mtime_ns}:{video_path.stat().st_size}"
                if st.session_state.get("download_key") != cache_key:
                    st.session_state.download_bytes = video_path.read_bytes()
                    st.session_state.download_key = cache_key
                st.download_button(
                    "Baixar vídeo",
                    data=st.session_state.download_bytes,
                    file_name=video_path.name,
                    mime="video/mp4",
                    use_container_width=True,
                )
            else:
                st.info(
                    f"O arquivo tem {tamanho_mb:.0f} MB. Use **Abrir pasta de saída** para copiá-lo com segurança."
                )
        if st.button("Abrir pasta de saída", use_container_width=True):
            _open_folder(SAIDA_DIR)
        if resultado.get("sequencia"):
            with st.expander("Sequência de clipes usada"):
                st.text("\n".join(resultado["sequencia"]))


def _gerar_video(**kwargs) -> None:
    audio_path: Path | None = kwargs["audio_path"]
    if audio_path is None:
        st.error("Envie o áudio da ativação antes de gerar o vídeo.")
        return

    pasta_path: Path = kwargs["pasta_path"]
    clips, avisos = inspect_background_folder(pasta_path)
    st.session_state.fundos_lista = clips
    st.session_state.fundos_avisos = avisos
    for aviso in avisos:
        st.warning(aviso)
    if not clips:
        st.error("Não há clipes válidos na pasta de fundos. O vídeo não foi gerado.")
        return

    if kwargs["usar_intro"] and kwargs["intro_file"] is None:
        st.error("A intro está ativada. Envie uma imagem ou um clipe para a intro.")
        return
    if kwargs["usar_outro"] and kwargs["outro_file"] is None:
        st.error("A tela final está ativada. Envie uma imagem ou um clipe para a tela final.")
        return
    if kwargs["usar_musica"] and kwargs["musica_file"] is None:
        st.error("A música de fundo está ativada. Envie o arquivo da música ou desmarque a opção.")
        return

    width, height = (1920, 1080) if kwargs["resolucao"] == "1920x1080" else (1280, 720)
    progress = st.progress(0, text="Preparando clipes...")
    status = st.empty()

    def on_progress(stage: str, fraction: float, message: str) -> None:
        weights = {
            "preparando": (0.00, 0.35),
            "sequencia": (0.35, 0.75),
            "audio": (0.75, 0.88),
            "exportando": (0.88, 1.00),
        }
        start, end = weights.get(stage, (0.0, 1.0))
        overall = start + (end - start) * max(0.0, min(fraction, 1.0))
        progress.progress(overall, text=message)
        status.info(message)

    work_dir = make_work_dir(TEMP_DIR)
    try:
        on_progress("preparando", 0.0, "Preparando clipes...")
        prontos, avisos_prep = prepare_background_clips(
            clips,
            CACHE_DIR,
            width,
            height,
            30,
            progress=on_progress,
        )
        for aviso in avisos_prep:
            st.warning(aviso)
        if not prontos:
            st.error("Nenhum clipe pôde ser preparado. Verifique os arquivos da pasta de fundos.")
            return

        on_progress("sequencia", 0.0, "Montando sequência...")
        timeline = build_timeline(
            prontos,
            target_duration=kwargs["audio_duration"],
            transition=kwargs["transition"],
            random_order=kwargs["ordem_aleatoria"],
            no_repeat_consecutive=kwargs["nao_repetir"],
        )

        intro_path = None
        outro_path = None
        music_path = None
        if kwargs["usar_intro"] and kwargs["intro_file"] is not None:
            intro_path = _save_upload(kwargs["intro_file"], UPLOAD_DIR, "intro")
        if kwargs["usar_outro"] and kwargs["outro_file"] is not None:
            outro_path = _save_upload(kwargs["outro_file"], UPLOAD_DIR, "outro")
        if kwargs["usar_musica"] and kwargs["musica_file"] is not None:
            music_path = _save_upload(kwargs["musica_file"], UPLOAD_DIR, "musica")

        settings = RenderSettings(
            width=width,
            height=height,
            fps=30,
            fade_out=2.0,
            title=kwargs["titulo"] or "",
            intro_enabled=bool(kwargs["usar_intro"]),
            intro_path=intro_path,
            intro_text=kwargs["intro_texto"] or "",
            intro_align=kwargs.get("intro_alinhamento") or "middle_center",
            intro_duration=kwargs["intro_duracao"],
            outro_enabled=bool(kwargs["usar_outro"]),
            outro_path=outro_path,
            outro_text=kwargs["outro_texto"] or "",
            outro_duration=kwargs["outro_duracao"],
            music_path=music_path,
            music_volume=kwargs["musica_volume"],
            output_dir=SAIDA_DIR,
        )
        result = render_video(
            timeline,
            audio_path,
            settings,
            work_dir,
            progress=on_progress,
        )
        avisos_finais = list(avisos_prep) + list(result.warnings)
        st.session_state.resultado = {
            "caminho": str(result.output_path),
            "nome": result.output_path.name,
            "duracao": result.duration,
            "avisos": avisos_finais,
            "sequencia": describe_timeline(timeline),
        }
        st.session_state.tocar_sino = True
        progress.progress(1.0, text="Vídeo pronto.")
        status.success("Geração concluída.")
    except (MediaError, ValueError, OSError) as exc:
        st.error(f"Não foi possível gerar o vídeo: {exc}")
    finally:
        cleanup_work_dir(work_dir)


if __name__ == "__main__":
    main()

# ACE Music V1 Flash — Local Apple Silicon (Metal) Demo

A minimal local showcase of **[ACE Music V1 Flash](https://acemusic.ai)** running 100% offline on a **MacBook Air M3 (16 GB unified memory, 10-core GPU)** using **[audio.cpp](https://github.com/0xShug0/audio.cpp)** with native **Metal** acceleration — no cloud API, no Python ML stack in the inference path.

![ACE Music V1 Flash Metal Demo UI](assets/demo-screenshot.png)

## Generated Samples (M3 Air · 16 GB · Q4_0 · Metal)

All tracks below were generated locally on an M3 MacBook Air with `mem_saver=true` (48 kHz stereo WAV, transcoded to AAC `.m4a` for the repo):

| Sample | Style & Lyrics | Length | Steps | M3 Air Time | Audio |
|---|---|---:|---:|---:|---|
| **Lo-Fi w/ English Vocals** | Rhodes electric piano, vinyl crackle, boom-bap (82 BPM) + verse/chorus lyrics | 15s | 15 | 91.8s | [Listen (`lofi-vocals-15s.m4a`)](samples/lofi-vocals-15s.m4a) |
| **Jazz Trio w/ Spanish Vocals** | Piano trio, upright bass, brushed snare + Spanish verse | 20s | 15 | 91.7s | [Listen (`jazz-trio-spanish-20s.m4a`)](samples/jazz-trio-spanish-20s.m4a) |
| **Lo-Fi Instrumental** | Mellow Rhodes electric piano & soft drums (82 BPM), no lyrics | 10s | 12 | 76.7s* | [Listen (`lofi-instrumental-10s.m4a`)](samples/lofi-instrumental-10s.m4a) |

*\*First cold run included Metal pipeline shader compilation.*

## How It Works

### Model: ACE Music V1 Flash (`Q4_0` GGUF)
- **Architecture:** Looped language model (Qwen3.5-2B backbone) + dual text encoders (caption + lyrics) + Diffusion Transformer (DiT) + stereo 48 kHz waveform decoder (VAE), packed into a single self-contained GGUF from [`audio-cpp/ACE-Music-V1-Flash-GGUF`](https://huggingface.co/audio-cpp/ACE-Music-V1-Flash-GGUF).
- **Why `Q4_0`?** At **4.6 GiB** on disk and **~5.3 GB** peak memory (with `mem_saver=true`), `Q4_0` fits comfortably inside 16 GB unified memory alongside macOS. For higher lyric fidelity, [`Q8_0`](https://huggingface.co/audio-cpp/ACE-Music-V1-Flash-GGUF) (~9 GB) is a drop-in swap.

### Runtime & Demo Stack
- **Inference engine:** [`audio.cpp`](https://github.com/0xShug0/audio.cpp) compiled in C++ (`Release`, `arm64`, embedded Metal shader library) with `--model-set custom --models ace_music` so only the ACE Music runtime is linked.
- **Memory optimization:** `--session-option mem_saver=true` offloads text encoding to CPU and caps waveform decoder tiles to 64 latent frames to avoid unified-memory swapping on 16 GB Macs.
- **Web UI (`demo/`):** Zero-dependency Python stdlib server ([`demo/server.py`](demo/server.py)) + single-file dark UI ([`demo/index.html`](demo/index.html)) that spawns `audiocpp_cli --backend metal`, streams live logs, supports cancellation, and persists track history.

## Quick Start (macOS Apple Silicon)

Requires Xcode Command Line Tools, `cmake`, `ninja`, and Python 3.

```bash
# 1. Clone and build audio.cpp with Metal (ace_music only)
git clone --depth 1 https://github.com/0xShug0/audio.cpp.git
cd audio.cpp
./scripts/build_metal.sh \
  --deployment-build \
  --build-type Release \
  --archs arm64 \
  --model-set custom \
  --models ace_music \
  --target audiocpp_cli
cd ..

# 2. Download the Q4_0 GGUF weights (4.6 GiB)
mkdir -p models
curl -L --fail -o models/ace-music-v1-flash-q4_0.gguf \
  "https://huggingface.co/audio-cpp/ACE-Music-V1-Flash-GGUF/resolve/main/ace-music-v1-flash-q4_0.gguf"

# 3. Start the local web demo
python3 demo/server.py --port 8787
```

Open `http://127.0.0.1:8787` to generate tracks locally.

## Credits & License

- **Model:** [ACE Music V1 Flash](https://huggingface.co/ACE-Music/ACE-Music-V1-Flash) by [ACE Music](https://acemusic.ai) (subject to the ACE Music V1 Flash Community License Agreement).
- **Runtime & GGUF:** [`audio.cpp`](https://github.com/0xShug0/audio.cpp) (Apache-2.0).

#!/usr/bin/env python3
"""按 lesson.json 的 lines 逐句调用百炼 qwen-audio-3.1-tts-plus 合成配音。

用法：
    python tts_batch.py --lesson lesson.json --assets-dir <project>/assets [--env .env]

特点：
    - 凭据从 .env 读取（DASHSCOPE_API_KEY / DASHSCOPE_WORKSPACE_ID），全程不打印密钥。
    - 每句独立保存为 line-01.wav、line-02.wav …，并修正 RIFF/data 头大小。
    - 单句失败只重试一次；仍失败则打印原因并退出（不无限重试）。
    - 输出 tts_report.json：每句实测时长、采样参数、峰值/RMS/尾部峰值、用量、request_id。
"""

import argparse
import datetime
import json
import os
import struct
import sys
import time
import urllib.error
import urllib.request

MODEL = "qwen-audio-3.1-tts-plus"
ENDPOINT = "https://{workspace}.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer"
SAMPLE_RATE = 24000
VOICES = {"longanlingxin_v3.1": "龙安灵心", "xunanchuan_v3.1": "许南川"}


def find_upwards(name, start=None):
    cur = os.path.abspath(start or os.getcwd())
    while True:
        cand = os.path.join(cur, name)
        if os.path.exists(cand):
            return cand
        parent = os.path.dirname(cur)
        if parent == cur:
            raise RuntimeError(f"未找到 {name}（已从 {start or os.getcwd()} 向上查找）")
        cur = parent


def load_env(path):
    values = {}
    with open(path, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def request_tts(text, voice, api_key, workspace):
    url = ENDPOINT.format(workspace=workspace)
    payload = {
        "model": MODEL,
        "input": {"text": text, "voice": voice, "format": "wav", "sample_rate": SAMPLE_RATE},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json; charset=utf-8",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            err = json.loads(body)
        except Exception:
            err = {}
        code = err.get("code", "")
        msg = err.get("message", body[:300])
        raise RuntimeError(f"HTTP {e.code} {code} {msg}".strip()) from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"网络错误：{e.reason}") from None


def fix_wav_header(raw):
    if len(raw) < 44 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE" or raw[36:40] != b"data":
        return raw
    b = bytearray(raw)
    struct.pack_into("<I", b, 4, len(b) - 8)
    struct.pack_into("<I", b, 40, len(b) - 44)
    return bytes(b)


def wav_info(raw):
    """解析 16-bit PCM WAV 的时长与基础电平统计。"""
    if len(raw) < 44 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise RuntimeError("返回内容不是合法的 WAV 文件")
    channels = struct.unpack_from("<H", raw, 22)[0]
    sample_rate = struct.unpack_from("<I", raw, 24)[0]
    byte_rate = struct.unpack_from("<I", raw, 28)[0]
    bits = struct.unpack_from("<H", raw, 34)[0]
    data_size = struct.unpack_from("<I", raw, 40)[0]
    if bits != 16 or channels != 1 or byte_rate == 0:
        raise RuntimeError(f"不符合预期音频格式：{bits}-bit / {channels}ch / byte_rate={byte_rate}")
    duration = data_size / byte_rate
    pcm = raw[44 : 44 + data_size]
    n = len(pcm) // 2
    if n == 0:
        raise RuntimeError("音频数据为空")
    samples = struct.unpack(f"<{n}h", pcm)
    peak = max(abs(x) for x in samples)
    rms = (sum(x * x for x in samples) / n) ** 0.5
    tail_n = min(n, int(sample_rate * 0.08))
    tail_peak = max(abs(x) for x in samples[n - tail_n :]) if tail_n else 0
    return {
        "duration": round(duration, 3),
        "sample_rate": sample_rate,
        "channels": channels,
        "bits": bits,
        "bytes": len(raw),
        "peak": peak,
        "rms": round(rms),
        "tail_peak": tail_peak,
    }


def synthesize_one(text, voice, out_path, api_key, workspace):
    last_err = None
    raw = None
    data = None
    for attempt in (1, 2):
        try:
            data = request_tts(text, voice, api_key, workspace)
            audio_url = data.get("output", {}).get("audio", {}).get("url")
            if not audio_url:
                raise RuntimeError(f"响应中缺少音频地址：{json.dumps(data, ensure_ascii=False)[:300]}")
            with urllib.request.urlopen(audio_url, timeout=120) as r:
                raw = r.read()
            break
        except Exception as e:  # noqa: BLE001
            last_err = e
            if attempt == 1:
                print(f"  [第 1 次失败] {e}；2 秒后重试一次…", file=sys.stderr)
                time.sleep(2)
    if raw is None or data is None:
        raise RuntimeError(f"重试后仍失败：{last_err}")

    wav = fix_wav_header(raw)
    info = wav_info(wav)
    if info["peak"] < 500:
        raise RuntimeError(f"音频疑似静音（peak={info['peak']}）")
    with open(out_path, "wb") as f:
        f.write(wav)
    info.update(
        {
            "text": text,
            "request_id": data.get("request_id", ""),
            "characters": data.get("usage", {}).get("characters"),
        }
    )
    return info


def main():
    parser = argparse.ArgumentParser(description=f"逐句合成 lesson.json 中的旁白（{MODEL}）")
    parser.add_argument("--lesson", required=True, help="lesson.json 路径")
    parser.add_argument("--assets-dir", required=True, help="音频输出目录")
    parser.add_argument("--env", help=".env 路径（默认从当前目录向上查找）")
    args = parser.parse_args()

    with open(args.lesson, "r", encoding="utf-8") as f:
        lesson = json.load(f)
    lines = [s.strip() for s in lesson.get("lines", []) if s.strip()]
    if not lines:
        raise SystemExit("lesson.json 缺少 lines（至少 1 句）")
    voice = lesson.get("voice") or "longanlingxin_v3.1"
    if voice not in VOICES:
        raise SystemExit(f"不支持的音色：{voice}（可选：{', '.join(VOICES)}）")

    env_path = args.env or find_upwards(".env")
    env = load_env(env_path)
    api_key = env.get("DASHSCOPE_API_KEY", "")
    workspace = env.get("DASHSCOPE_WORKSPACE_ID", "")
    if not api_key or not workspace:
        raise SystemExit(f"{env_path} 中缺少 DASHSCOPE_API_KEY 或 DASHSCOPE_WORKSPACE_ID")

    os.makedirs(args.assets_dir, exist_ok=True)
    items = []
    for i, text in enumerate(lines, start=1):
        name = f"line-{i:02d}.wav"
        out_path = os.path.join(args.assets_dir, name)
        print(f"[{i}/{len(lines)}] 合成 {name}：{text}")
        try:
            info = synthesize_one(text, voice, out_path, api_key, workspace)
        except Exception as e:  # noqa: BLE001
            raise SystemExit(f"第 {i} 句合成失败：{e}")
        info["index"] = i
        info["file"] = name
        items.append(info)
        print(
            f"  -> 时长 {info['duration']:.2f}s，{info['bytes']} 字节，"
            f"peak={info['peak']}，tail80ms={info['tail_peak']}，chars={info['characters']}，"
            f"request_id={info['request_id']}"
        )

    report = {
        "model": MODEL,
        "voice": voice,
        "voice_name": VOICES[voice],
        "env_file": os.path.abspath(env_path),
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "items": items,
    }
    report_path = os.path.join(args.assets_dir, "tts_report.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    total = sum(it["duration"] for it in items)
    print(f"完成 {len(items)} 句，音频合计 {total:.2f}s；报告：{report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

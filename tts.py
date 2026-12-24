#!/usr/bin/env python3
"""百炼 qwen-audio-3.1-tts-plus 语音合成小工具。

用法：
    python tts.py -t "要合成的文案" -v longanlingxin_v3.1
    python tts.py -t "要合成的文案" -v xunanchuan_v3.1 -o out.wav
    python tts.py --list-voices

说明：
    - 从当前目录的 .env 读取 DASHSCOPE_API_KEY / DASHSCOPE_WORKSPACE_ID，不打印密钥。
    - 失败时说明原因，最多重试一次（首次 + 重试 1 次）。
"""

import argparse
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

VOICES = {
    "longanlingxin_v3.1": "龙安灵心",
    "xunanchuan_v3.1": "许南川",
}

DEFAULT_TEXT = "许愿可以开始，验收才能交付。"


def load_env(path=".env"):
    """读取 .env 文件，返回键值对。"""
    if not os.path.exists(path):
        raise RuntimeError(f"未找到 {path}，请先创建并填入 DASHSCOPE_API_KEY / DASHSCOPE_WORKSPACE_ID")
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
    """调用一次合成接口，返回响应 JSON。"""
    url = ENDPOINT.format(workspace=workspace)
    payload = {
        "model": MODEL,
        "input": {
            "text": text,
            "voice": voice,
            "format": "wav",
            "sample_rate": SAMPLE_RATE,
        },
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
    """百炼 WAV 头的 RIFF/data 大小是流式占位值，这里按实际文件长度修正。"""
    if len(raw) < 44 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE" or raw[36:40] != b"data":
        return raw
    b = bytearray(raw)
    struct.pack_into("<I", b, 4, len(b) - 8)
    struct.pack_into("<I", b, 40, len(b) - 44)
    return bytes(b)


def wav_duration(raw):
    """按 WAV 头的 byteRate 和 data 大小计算时长（秒）。"""
    if len(raw) < 44 or raw[:4] != b"RIFF":
        return None
    byte_rate = struct.unpack_from("<I", raw, 28)[0]
    data_size = struct.unpack_from("<I", raw, 40)[0]
    if byte_rate == 0:
        return None
    return data_size / byte_rate


def synthesize(text, voice, out_path, api_key, workspace):
    """合成并保存音频；失败时最多重试一次。"""
    last_err = None
    data = None
    raw = None
    for attempt in (1, 2):
        try:
            data = request_tts(text, voice, api_key, workspace)
            audio_url = data.get("output", {}).get("audio", {}).get("url")
            if not audio_url:
                raise RuntimeError(f"响应中缺少音频地址：{json.dumps(data, ensure_ascii=False)[:300]}")
            with urllib.request.urlopen(audio_url, timeout=120) as r:
                raw = r.read()
            break
        except Exception as e:
            last_err = e
            if attempt == 1:
                print(f"[第 1 次失败] {e}；2 秒后重试一次…", file=sys.stderr)
                time.sleep(2)
    if raw is None or data is None:
        raise RuntimeError(f"重试后仍失败：{last_err}")

    wav = fix_wav_header(raw)
    with open(out_path, "wb") as f:
        f.write(wav)

    return {
        "path": os.path.abspath(out_path),
        "bytes": len(wav),
        "duration": wav_duration(wav),
        "request_id": data.get("request_id", ""),
        "characters": data.get("usage", {}).get("characters"),
    }


def main():
    parser = argparse.ArgumentParser(description=f"用百炼 {MODEL} 合成中文语音（WAV）")
    parser.add_argument("-t", "--text", default=DEFAULT_TEXT, help=f"要合成的文案（默认：{DEFAULT_TEXT}）")
    parser.add_argument(
        "-v", "--voice", choices=list(VOICES), default="longanlingxin_v3.1",
        help="音色：longanlingxin_v3.1（龙安灵心）或 xunanchuan_v3.1（许南川）",
    )
    parser.add_argument("-o", "--out", help="输出文件路径（默认 tts_<voice>.wav）")
    parser.add_argument("--list-voices", action="store_true", help="列出可用音色后退出")
    args = parser.parse_args()

    if args.list_voices:
        for voice_id, name in VOICES.items():
            print(f"{voice_id}\t{name}")
        return 0

    out_path = args.out or f"tts_{args.voice}.wav"
    try:
        env = load_env()
        api_key = env.get("DASHSCOPE_API_KEY", "")
        workspace = env.get("DASHSCOPE_WORKSPACE_ID", "")
        if not api_key or not workspace:
            raise RuntimeError(".env 中缺少 DASHSCOPE_API_KEY 或 DASHSCOPE_WORKSPACE_ID")
        info = synthesize(args.text, args.voice, out_path, api_key, workspace)
    except Exception as e:
        print(f"合成失败：{e}", file=sys.stderr)
        return 1

    print(f"音色：{VOICES[args.voice]}（{args.voice}）")
    print(f"文案：{args.text}")
    print(f"音频：{info['path']}（{info['bytes']} 字节）")
    print(f"时长：{info['duration']:.2f} 秒")
    print(f"request_id：{info['request_id']}，用量 characters={info['characters']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

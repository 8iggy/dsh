import re
from pathlib import Path

BASE = Path(__file__).resolve().parent

SD_CLI = BASE / "bin" / "sd-cli.exe"

MODEL_SDXL = BASE / "models" / "checkpoints" / "sdxl.safetensors"

LORA_DIR = BASE / "models" / "loras"

ESRGAN = BASE / "models" / "esrgan" / "RealESRGAN_x4plus.pth"

OUT_DIR = BASE / "output"

DEFAULT_NEGATIVE = (
    "lowres, worst quality, low quality, normal quality, blurry, jpeg artifacts, "
    "bad anatomy, bad proportions, bad hands, extra fingers, missing fingers, "
    "fused fingers, extra digit, extra limbs, malformed limbs, deformed, mutated, "
    "disfigured, ugly, duplicate, watermark, signature, text, username, cropped, out of frame"
)

QUALITY_TAIL_SDXL = "realistic photo, natural skin texture, sharp focus, highly detailed"

ARCHS = {
    "sdxl": {
        "model": MODEL_SDXL, "lora": "dmd2_sdxl_4step_lora_fp16", "lora_weight": 1.0,
        "width": 1024, "height": 1024, "steps": 8, "cfg": 1.0, "count": 2,
        "sampler": "lcm", "scheduler": "sgm_uniform", "clip_skip": 2, "tail": QUALITY_TAIL_SDXL,
    },
}

def has_cjk(s: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", s))

def build_cmd(ac, prompt, negative, seed, steps, cfg, width, height, out: Path, offload=False):
    cmd = [
        str(SD_CLI),
        "--model", str(ac["model"]),
        "--lora-model-dir", str(LORA_DIR),
        "--prompt", prompt,
        "--negative-prompt", negative,
        "--width", str(width),
        "--height", str(height),
        "--steps", str(steps),
        "--cfg-scale", str(cfg),
        "--sampling-method", ac["sampler"],
        "--scheduler", ac["scheduler"],
        "--seed", str(seed),
        "--output", str(out),
    ]
    if ac["clip_skip"]:
        cmd += ["--clip-skip", str(ac["clip_skip"])]
    if offload:
        cmd += ["--offload-to-cpu"]
    return cmd

def build_upscale_cmd(src: Path, dst: Path):
    # 这版 sd-cli 不能在一次 img_gen 里顺带放大 (报 requires DGL), 必须单独跑 -M upscale
    return [
        str(SD_CLI), "-M", "upscale",
        "--upscale-model", str(ESRGAN),
        "--upscale-repeats", "1",
        "--upscale-tile-size", "128",
        "-i", str(src),
        "-o", str(dst),
    ]

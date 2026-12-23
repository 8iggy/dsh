"""Single-shot adapter. Importing this module never loads the SD project."""
from __future__ import annotations

import json
import runpy
import secrets
import subprocess
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace

BASE = Path(Path(__file__).resolve().parents[1] / 'local-sd')


class Cancelled(RuntimeError):
    """The caller requested cancellation before publication."""


def _check(stop):
    if stop.is_set():
        raise Cancelled('已停止生成')


def _load():
    # A non-main run name skips the CLI and avoids a pyc beside the original.
    return SimpleNamespace(**runpy.run_path(str(BASE / 'gen_pro.py'), run_name='_studio_gen_pro'))


def _size(source, bounds):
    w, h = source
    scale = min(bounds[0] / w, bounds[1] / h)
    target = tuple(round(x * scale / 8) * 8 for x in source)
    if min(target) < 64:
        raise ValueError('参考图比例过于狭长，缩放后短边不足 64 像素')
    return target


def _prepare(ref, mask, bounds, work):
    from PIL import Image, ImageOps

    with Image.open(ref) as src:
        image = ImageOps.exif_transpose(src).convert('RGB')
    size = _size(image.size, bounds)
    if mask is not None:
        with Image.open(mask) as src:
            stencil = ImageOps.exif_transpose(src)
            if stencil.size != image.size:
                raise ValueError(f'蒙版尺寸 {stencil.size} 与参考图 {image.size} 不一致')
            stencil = stencil.convert('L').point(lambda v: 255 if v >= 128 else 0)
        if size != stencil.size:
            stencil = stencil.resize(size, Image.Resampling.NEAREST)
        stencil.save(work / 'mask.png')
    if size != image.size:
        image = image.resize(size, Image.Resampling.LANCZOS)
    image.save(work / 'init.png')
    return size


def _run(cmd, output, stop):
    # File redirection avoids blocking on a silent CLI or filling an unread pipe.
    with tempfile.TemporaryFile(mode='w+b') as log:
        _check(stop)
        with subprocess.Popen(cmd, cwd=BASE, stdin=subprocess.DEVNULL, stdout=log,
                              stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
            while proc.poll() is None:
                if stop.wait(0.15):
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    raise Cancelled('已停止生成')
            _check(stop)
            if proc.returncode or not output.is_file() or not output.stat().st_size:
                log.seek(0)
                tail = b''.join(deque(log, maxlen=20)).decode('utf-8', 'replace').splitlines()
                reason = f'退出码 {proc.returncode}' if proc.returncode else '未写入成品'
                raise RuntimeError(f'sd-cli {reason}\n' + '\n'.join(tail[-20:]))


def render(text: str, ref: Path | None, mask: Path | None, strength: float,
           stop: threading.Event, max_side: int = 1024, offload: bool = False,
           vae_tiling: bool = False, *, ratio: str | None = None,
           upscale: bool = False) -> tuple[Path, int, float]:
    """Render one English prompt synchronously; call on the queue worker."""
    start = time.monotonic()
    _check(stop)
    text = text.strip()
    if not text or '<lora:' in text.lower():
        raise ValueError('请输入非空提示词，LoRA 由引擎统一加载')
    if mask is not None and ref is None:
        raise ValueError('使用蒙版需要参考图')
    if not 0 <= strength <= 1:
        raise ValueError('重绘强度应在 0 到 1 之间')
    pro = _load()
    if pro.has_cjk(text):
        raise ValueError('提示词中还有未翻译的中文')
    ac = pro.ARCHS['sdxl']
    prompt = text + f" <lora:{ac['lora']}:{ac['lora_weight']}>"
    seed = secrets.randbelow(2_147_483_645) + 1
    pro.OUT_DIR.mkdir(parents=True, exist_ok=True)
    result = pro.OUT_DIR / f'studio_{secrets.token_hex(8)}_s{seed}.png'
    with tempfile.TemporaryDirectory(dir=pro.OUT_DIR, prefix='.studio-') as folder:
        work = Path(folder)
        stage = work / result.name
        size = ac['width'], ac['height']
        if ref is not None:
            size = _prepare(ref, mask, (max_side, max_side), work)
        elif ratio is not None:
            size = {'1:1': (1024, 1024), '2:3': (768, 1152), '3:2': (1152, 768)}[ratio]
        base = work / 'base.png' if upscale else stage
        cmd = pro.build_cmd(ac, prompt, pro.DEFAULT_NEGATIVE, seed, ac['steps'], ac['cfg'],
                            *size, base)
        if ref is not None:
            cmd += ['--init-img', str(work / 'init.png'), '--strength', str(strength)]
            if mask is not None:
                cmd += ['--mask', str(work / 'mask.png')]
        if offload:
            cmd += ['--offload-to-cpu']
        if vae_tiling:
            cmd += ['--vae-tiling']
        _run(cmd, base, stop)
        if upscale:
            _check(stop)
            _run(pro.build_upscale_cmd(base, stage), stage, stop)
        elapsed = time.monotonic() - start
        metadata = dict(ac, arch='sdxl', count=1, width=size[0], height=size[1], seed=seed,
                        seconds=elapsed, text=text, prompt=prompt, negative=pro.DEFAULT_NEGATIVE,
                        ref=ref, mask=mask, strength=strength if ref is not None else None,
                        upscale=upscale, output=result)
        params = stage.with_suffix('.json')
        params.write_text(json.dumps(metadata, ensure_ascii=False, indent=2, default=str),
                          encoding='utf-8')
        _check(stop)
        stage.rename(result)
        try:
            params.rename(result.with_suffix('.json'))
        except OSError:
            result.unlink(missing_ok=True)
            raise
    return result, seed, elapsed

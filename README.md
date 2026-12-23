# DSH 光屿 · 本地图像工作室

本版保留二维网页、Tk 桌面端、提示词改写和 SDXL 命令构建。gen_pro.py 只提供工作室使用的函数，不能单独作为命令行工具运行。

## Windows 部署

在项目根目录使用带 Tk 的 Python 3.11 或更新版本，在 PowerShell 运行以下命令。

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install "Pillow>=10"
.\.venv\Scripts\python.exe -B studio/web_server.py
~~~

访问 http://127.0.0.1:18764/ 。按 Ctrl+C 停止服务。桌面版可单独运行 `.\.venv\Scripts\python.exe -B studio/studio.py`。英文直接使用。中文优先请求本机 11434 端口的 Ollama，可选安装后运行 ollama pull qwen2.5:3b-instruct。不可用时仅支持内置词典，未识别的内容请改用英文。

## 本地推理依赖

请自行取得有使用授权的兼容文件，按以下相对路径放置，缺失时仍可打开网页。

- local-sd/bin/sd-cli.exe 和配套动态库，使用 stable-diffusion.cpp 的 Windows 版本。用 --help 检查是否支持 lcm、sgm_uniform、--clip-skip、--init-img 和 --mask。
- local-sd/models/checkpoints/sdxl.safetensors 放置兼容 SDXL 的单文件模型。
- local-sd/models/loras/dmd2_sdxl_4step_lora_fp16.safetensors 是默认配方所需的 LoRA。
- local-sd/models/esrgan/RealESRGAN_x4plus.pth 仅高清放大时需要，同时要求命令行支持 -M upscale。

Infinite Gen N 和 QingLanPierce 为独立第三方插件，请从各自公开上游获取。本版不含其源码，二维工作室可独立启动。

## 本地数据

仅供可信单机使用，请勿对外转发端口。网页端会索引 local-sd/output 下的图片及同名 JSON。提示词、参考图路径、上传文件、历史和收藏可能保存在该目录与 studio/.studio 中。请勿分享这些目录。仓库仅允许跟踪列出的源文件和说明。

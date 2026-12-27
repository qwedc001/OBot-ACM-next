# OBot-ACM Bot

Python 3.12 和 NoneBot2 机器人。请在仓库根目录运行 `git submodule update --init --recursive`，再用 `uv sync --locked --extra render` 安装带绘图支持的依赖。

OBot 自绘图片由独立进程生成。打包前请确认 `framework/views/assets/na1co-sans` 已检出。Wheel 随附 Na1co Sans Medium、Bold、Black 和 OFL 许可。Peeper 榜单功能需要完整的仓库和固定子模块。开发接入和离线验证见仓库中的 `docs/design.md` 和 `docs/boards.md`。

# 大海贼探险物语 DX 存档修改器

非官方 Windows 工具，适用于 Steam 单机版。可修改金币、奖牌、体力与物资，以及体力和物资上限。

## 使用

使用带 Tk 的 Python 3.10，运行 `py -3 hss_save_editor.py`。先保存并退出游戏，另行备份存档。未自动识别时，点「选择存档」，从游戏安装目录下的 `saves` 数字子目录选择非空进度档。核对原值，先设置上限再补满，确认后点「备份并写入」。版本不匹配时不要写入。

备份保存在当前用户主目录的 `HighSeaSagaBackups` 下。恢复备份会回退整个进度。程序在本机处理文件，无需联网；请勿公开存档、备份或带账号路径的截图。

## 可选：本地打包

```powershell
py -3 -m pip install -r requirements-build.txt
py -3 -m PyInstaller --onefile --windowed --name HighSeaSagaSaveEditor hss_save_editor.py
```

# 把同一个 E.V.E. 从 Windows 带到树莓派

**两端都用相同的 v1.0.0 源码，迁移全程关闭引擎。** 核对成功后只在新端启动。不要在新端执行 `--birth`，不要用旧端同时陪伴。两台机器的写锁彼此独立，工具无法阻止离线副本各自发展。

开始前，在 Windows 保存一份[整套备份](SAFEGUARD.md)。另把同版本的纯源码放在树莓派用户目录下一个新项目文件夹中，保留上级目录的写权限。新项目内必须没有 `data`，其上一级的 `EVE_backups/项目文件夹名/` 也必须不存在。已有空目录也会拒绝导入，请换新位置，保留原件。两端使用同一套文件名即可，项目目录名可以不同。

## 1　Windows 导出

在正式项目目录打开 PowerShell。用能读取本机记忆的 Windows 账户运行。先安装本机所需的迁移依赖。文件名可自选，放在项目和对应备份目录之外。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-portable.txt
.\.venv\Scripts\python.exe -B -E -s -X utf8 -m life_engine.portable export ..\eve.evepack
.\.venv\Scripts\python.exe -B -E -s -X utf8 -m life_engine.portable verify ..\eve.evepack
```

交互式终端会要求输入独立的迁移口令，导出时输入两次。选长且不可预测的口令，至少 12 个字符。勿使用 API 密钥、操作系统密码或常用密码。口令不会写入命令行或文件。妥善另存口令，丢失后只能从仍可读取的原端重新导出。

确认显示核对成功并记下周期数。将 `eve.evepack` 原样复制到树莓派的项目目录旁，例中放在项目的上一级。不要附带 Windows 虚拟环境、项目的 data 或任何密钥文件。导出不会覆盖同名文件，也不会停用旧端。**从此保持旧端停机。**

## 2　树莓派导入并核对

选择以后实际运行 E.V.E. 的普通 Linux 账户，用该账户登录终端并进入新项目目录。不要以其他账户或 sudo 启动。示例假定 Python 3.11 或以上且可创建虚拟环境。联网安装依赖后，迁移命令本身不需要网络。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-portable.txt
.venv/bin/python -B -E -s -X utf8 -m life_engine.portable import ../eve.evepack
.venv/bin/python -B -E -s -X utf8 -m life_engine.portable verify ../eve.evepack
.venv/bin/python -B -E -s -X utf8 -m life_engine.safeguard --check
```

导入和核验各输入一次相同口令。工具先在隔离目录验证包内文件、身份、周期、出生记录、成长状态、加密记忆及其外部标记。全部通过后才放置存档，再读回核对。命令不会启动循环。对照两端显示的周期，确认 `verify` 和存档检查都通过后，按本项目启动说明**只在树莓派运行**。若有开机自启服务，确保 Windows 端的旧服务不会再次拉起。

`verify` 对比的是包中状态和此刻的本机状态。启动后周期推进或新增记忆都会造成差异。若今后要搬回 Windows，请先停树莓派，按相同流程重新导出到新的文件，并在另一个未使用的同版本项目中导入。旧存档不自动合并。

## 隐私和限制

- 包中只含当前及上一份快照、完整事件日志、原始身份目录中的快照和原始日志、已存在的加密记忆内容与对应版本标记。兴趣、成长进度和实体互动统计随这些文件一起保留。其他备份、附加文件、环境变量、接口密钥和设备配置不随迁移导出。若已知存档中出现疑似接口密钥，程序会拒绝导出。检测无法识别所有敏感字符串，请勿把凭据录入个人记忆。
- 包使用 cryptography 的 Scrypt 和 Fernet。清单和文件分块均加密，文件内容按清单逐项核对。解密后的记忆只在进程内处理，落盘前会用目标账户的本机方式重新加密。快照和日志在目标目录保持原有格式，请保护目录、迁移包及备份，勿提交到 Git 或公开分享。
- Windows 本地继续使用当前账户的 DPAPI。Linux 首次写入记忆时，在运行账户的 `~/.eve-private/` 下创建随机密钥 `keepsakes.key`，目录权限 700，文件权限 600。请单独妥善备份密钥，勿放入项目、迁移包或源码仓库。Linux 上保留原文件名 `chat-notes.dpapi`，使用 Linux 本机密钥解密。无头服务须使用同一用户及主目录，无需迁移口令。若密钥缺失、权限不符或内容损坏，程序会停止读取，勿自行替换密钥。
- 旧端文件未被锁定为只读。没有跨机同步或自动防分叉。若核验不一致，先保持两端停机，保留两份数据和包，查明哪一端包含最新经历。迁移时需要存档副本空间及约 64 MiB 的密钥派生工作内存。若复制或放置文件过程中断，可能留下部分文件，勿强行删除或覆盖，优先换全新目录重新核验。

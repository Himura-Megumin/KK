# KK修复饰品头发落地 1.1

一个免费的 Windows 小工具，用于修复 Koikatsu `.zipmod` 中能明确匹配的空 Renderer 引用，并清理根骨骼引用明确为空的 DynamicBone。

Windows 版可从 [GitHub Releases](https://github.com/Himura-Megumin/KK/releases) 下载。使用说明提供[中文](manuals/zh-CN_使用说明.txt)、[English](manuals/en_English_Instructions.txt)、[日本語](manuals/ja_日本語_使い方.txt)、[한국어](manuals/ko_한국어_사용법.txt)和[Русский](manuals/ru_Русский_Инструкция.txt)。

## 使用

1. 解压 Windows 下载包，把一个或多个 `.zipmod` 文件拖到 `KK修复饰品头发落地.exe` 图标上。
2. 程序扫描包内 UnityBundle。修复成功时，会在原文件旁生成 `原文件名_修复版_Fixed.zipmod` 和修复报告。
3. 检查报告，将原包停用或移出 mods，再单独启用修复版。
4. 完整重启 KK/Studio 后确认饰品是否正确挂接。

原包不会被覆盖，工具只处理拖入的文件，在输入文件旁保存结果。修复包保留原 MOD GUID，因此不能与原包同时启用。

## 修复范围

- Renderer 修复仅处理脚本名为 `ChaAccessoryComponent` 的对象。
- `rendNormal` 列表含空引用时，沿该组件所在 GameObject 的 Transform 子层级查找 MeshRenderer 和 SkinnedMeshRenderer。
- 只有当前组件的已有引用都属于该子层级、且子层级没有嵌套的 `ChaAccessoryComponent` 时，且仅有一个未分配的候选、rendAlpha 与 rendHair 为空时，才补入该引用。
- Renderer 归属不明确时，把原因写入报告。若同时有可独立清理的空根 DynamicBone，仍可生成仅清理骨骼的副本。UnityBundle 读取或写回校验失败时整包停止。
- 1.1 只摘除并禁用已挂载、脚本身份可确认、`m_Root` 明确为 `(FileID=0, PathID=0)` 的 DynamicBone。保留有根、跨文件或状态无法确定的骨骼以及所有植入组件和碰撞体。对产物复扫时，已摘除组件不会再计入清理。

它不能诊断所有饰品掉地原因，也不保证其他结构或其他类型问题可以自动修复。修复候选需由用户在 KK/Studio 中实测。

## 开发和构建

源码需要 Python 3.10 或更新版本及 `requirements.txt` 中的 UnityPy。构建 exe 还需要 PyInstaller。

```powershell
py -m pip install -r requirements.txt
py -m pip install PyInstaller
```

双击 `build.bat` 构建。产物在 `dist\KK修复饰品头发落地.exe`。

## 1.0 已验证样本

使用用户提供的凯茜娅原始 zipmod 执行端到端校验。工具自动识别并补齐三个饰品组件，路径结果为 `560 → [2643]`、`579 → [2617]`、`600 → [2645, 2549]`。UnityPy 回读、修复包 ZIP 完整性及未修改条目一致性检查通过。游戏/Studio 运行验证由用户完成。

## 反馈和贡献

欢迎通过 [Issues](https://github.com/Himura-Megumin/KK/issues) 报告问题、建议功能，或提交 Pull Request。反馈时请附工具版本、KK 或 Studio 版本、复现步骤以及去除个人路径后的修复报告。

## 许可

源码公开。可用工具做付费动画、接单等商业创作，也可免费分享原版或修改版。销售工具本身、收费提供下载，或随付费整合包分发原版或修改版，需取得作者书面授权。完整条款见 [LICENSE](LICENSE)。

from __future__ import annotations

import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import UnityPy


APP_NAME = "KK修复饰品头发落地"
APP_VERSION = "1.1"
ACCESSORY_SCRIPT = "ChaAccessoryComponent"
RENDERER_TYPES = {"MeshRenderer", "SkinnedMeshRenderer"}


@dataclass
class ComponentInfo:
    path_id: int
    tree: dict[str, Any]
    game_object_id: int


@dataclass
class Repair:
    bundle_name: str
    component_path_id: int
    game_object_name: str
    renderer_path_ids: list[int]


@dataclass
class DynamicBoneCleanup:
    bundle_name: str
    component_path_id: int
    game_object_path_id: int


def pointer_id(pointer: dict[str, Any] | None) -> int:
    if not pointer or pointer.get("m_FileID", 0) != 0:
        return 0
    return int(pointer.get("m_PathID", 0))


def analyze_bundle(bundle_bytes: bytes, bundle_name: str) -> tuple[bytes | None, list[Repair], list[str]]:
    environment = UnityPy.load(bundle_bytes)
    if len(environment.assets) != 1:
        return None, [], ["Bundle 含多个或缺少资源文件，无法唯一解析本地引用。"]
    objects = {int(obj.path_id): obj for obj in environment.objects}
    trees: dict[int, dict[str, Any]] = {}
    for path_id, obj in objects.items():
        if obj.type.name in {"GameObject", "MonoBehaviour", "MonoScript", "Transform", "RectTransform", *RENDERER_TYPES}:
            try:
                trees[path_id] = obj.read_typetree()
            except Exception as exc:
                raise ValueError(f"无法读取组件 {path_id}") from exc

    script_names: dict[int, str] = {}
    for path_id, obj in objects.items():
        if obj.type.name == "MonoScript":
            tree = trees.get(path_id, {})
            script_names[path_id] = str(tree.get("m_ClassName") or tree.get("m_Name") or "")

    game_object_names: dict[int, str] = {}
    for path_id, obj in objects.items():
        if obj.type.name == "GameObject":
            game_object_names[path_id] = str(trees.get(path_id, {}).get("m_Name", ""))

    transform_for_game_object: dict[int, int] = {}
    children_for_transform: dict[int, list[int]] = {}
    for path_id, obj in objects.items():
        if obj.type.name not in {"Transform", "RectTransform"}:
            continue
        tree = trees.get(path_id, {})
        game_object_id = pointer_id(tree.get("m_GameObject"))
        if game_object_id:
            transform_for_game_object[game_object_id] = path_id
        children_for_transform[path_id] = [
            child_id
            for child in tree.get("m_Children", [])
            if (child_id := pointer_id(child))
        ]

    renderers_for_game_object: dict[int, list[int]] = {}
    for path_id, obj in objects.items():
        if obj.type.name not in RENDERER_TYPES:
            continue
        game_object_id = pointer_id(trees.get(path_id, {}).get("m_GameObject"))
        if game_object_id:
            renderers_for_game_object.setdefault(game_object_id, []).append(path_id)

    accessories: list[ComponentInfo] = []
    for path_id, obj in objects.items():
        if obj.type.name != "MonoBehaviour":
            continue
        tree = trees.get(path_id)
        if not tree or "rendNormal" not in tree:
            continue
        script_name = script_names.get(pointer_id(tree.get("m_Script")), "")
        if script_name != ACCESSORY_SCRIPT:
            continue
        accessories.append(
            ComponentInfo(
                path_id=path_id,
                tree=tree,
                game_object_id=pointer_id(tree.get("m_GameObject")),
            )
        )

    if not accessories:
        return None, [], []

    accessory_by_game_object = {item.game_object_id: item.path_id for item in accessories}
    repairs: list[Repair] = []
    issues: list[str] = []

    for accessory in accessories:
        original_refs = accessory.tree.get("rendNormal", [])
        if not isinstance(original_refs, list) or not original_refs:
            continue
        if any(ref.get("m_FileID", 0) != 0 for ref in original_refs if isinstance(ref, dict)):
            issues.append(f"组件 {accessory.path_id} 含外部文件引用，无法安全自动补齐。")
            continue
        null_count = sum(int(ref.get("m_PathID", 0)) == 0 for ref in original_refs)
        if not null_count:
            continue

        root_transform_id = transform_for_game_object.get(accessory.game_object_id, 0)
        if not root_transform_id:
            issues.append(f"组件 {accessory.path_id} 没有可读取的 Transform，无法自动匹配 Renderer。")
            continue

        game_object_order: list[int] = []
        transform_stack = [root_transform_id]
        visited_transforms: set[int] = set()
        while transform_stack:
            transform_id = transform_stack.pop()
            if transform_id in visited_transforms:
                continue
            visited_transforms.add(transform_id)
            transform_tree = trees.get(transform_id, {})
            game_object_id = pointer_id(transform_tree.get("m_GameObject"))
            if game_object_id:
                game_object_order.append(game_object_id)
            transform_stack.extend(reversed(children_for_transform.get(transform_id, [])))

        nested_accessories = [
            accessory_by_game_object[game_object_id]
            for game_object_id in game_object_order[1:]
            if game_object_id in accessory_by_game_object
        ]
        if nested_accessories:
            issues.append(
                f"组件 {accessory.path_id} 的子层级包含另一个饰品组件，Renderer 归属不明确。"
            )
            continue

        renderer_ids: list[int] = []
        for game_object_id in game_object_order:
            renderer_ids.extend(renderers_for_game_object.get(game_object_id, []))
        renderer_ids = list(dict.fromkeys(renderer_ids))
        existing_ids = [pointer_id(ref) for ref in original_refs if pointer_id(ref)]
        missing_ids = [item for item in renderer_ids if item not in existing_ids]
        if (len(missing_ids) != 1 or any(item not in renderer_ids for item in existing_ids)
                or accessory.tree.get("rendAlpha") or accessory.tree.get("rendHair")):
            issues.append(f"组件 {accessory.path_id} 无法唯一匹配缺失的普通 Renderer。")
            continue

        completed_ids = existing_ids + missing_ids
        accessory.tree["rendNormal"] = [
            {"m_FileID": 0, "m_PathID": renderer_id} for renderer_id in completed_ids
        ]
        objects[accessory.path_id].save_typetree(accessory.tree)
        repairs.append(
            Repair(
                bundle_name=bundle_name,
                component_path_id=accessory.path_id,
                game_object_name=game_object_names.get(accessory.game_object_id, "(未命名)"),
                renderer_path_ids=completed_ids,
            )
        )

    if issues:
        return None, repairs, issues
    if not repairs:
        return None, [], []
    saved = environment.file.save(packer="original")
    verified = UnityPy.load(saved)
    lookup = {obj.path_id: obj for obj in verified.objects}
    for repair in repairs:
        refs = lookup[repair.component_path_id].read_typetree()["rendNormal"]
        if ([pointer_id(ref) for ref in refs] != repair.renderer_path_ids
                or any(lookup[pointer_id(ref)].type.name not in RENDERER_TYPES for ref in refs)):
            raise ValueError("写入后的 Renderer 引用校验失败。")
    return saved, repairs, []


def unique_output_path(input_path: Path, suffix: str) -> Path:
    candidate = input_path.with_name(f"{input_path.stem}{suffix}{input_path.suffix}")
    index = 2
    while candidate.exists():
        candidate = input_path.with_name(f"{input_path.stem}{suffix}_{index}{input_path.suffix}")
        index += 1
    return candidate


def clean_empty_dynamic_bones(bundle_bytes: bytes, bundle_name: str) -> tuple[bytes, list[DynamicBoneCleanup]]:
    environment = UnityPy.load(bundle_bytes)
    if not environment.assets:
        raise ValueError("未找到可读取的序列化资源文件。")
    if len(environment.assets) > 1:
        return bundle_bytes, []
    objects = {obj.path_id: obj for obj in environment.objects}
    script_ids = {
        path_id for path_id, obj in objects.items()
        if obj.type.name == "MonoScript" and obj.read_typetree().get("m_ClassName") == "DynamicBone"
    }
    if not script_ids:
        return bundle_bytes, []

    hosts = {}
    for path_id, obj in objects.items():
        if obj.type.name == "GameObject":
            hosts[path_id] = obj.read_typetree()
    component_hosts = {}
    for host_id, tree in hosts.items():
        for entry in tree["m_Component"]:
            component_hosts.setdefault(pointer_id(entry["component"]), []).append(host_id)

    cleanups = []
    changed_hosts = set()
    for path_id, obj in objects.items():
        if obj.type.name != "MonoBehaviour":
            continue
        tree = obj.read_typetree()
        if pointer_id(tree.get("m_Script")) not in script_ids:
            continue
        root = tree.get("m_Root")
        if not isinstance(root, dict) or root.get("m_FileID") != 0 or root.get("m_PathID") != 0:
            continue
        host_id = pointer_id(tree.get("m_GameObject"))
        if not host_id or component_hosts.get(path_id) != [host_id] or "m_Enabled" not in tree:
            continue
        host = hosts[host_id]
        host["m_Component"] = [entry for entry in host["m_Component"] if pointer_id(entry["component"]) != path_id]
        changed_hosts.add(host_id)
        tree["m_Enabled"] = 0
        obj.save_typetree(tree)
        cleanups.append(DynamicBoneCleanup(bundle_name, path_id, host_id))

    if not cleanups:
        return bundle_bytes, []
    for host_id in changed_hosts:
        objects[host_id].save_typetree(hosts[host_id])
    saved = environment.file.save(packer="original")
    verified = {obj.path_id: obj for obj in UnityPy.load(saved).objects}
    for host_id in changed_hosts:
        if verified[host_id].read_typetree()["m_Component"] != hosts[host_id]["m_Component"]:
            raise ValueError(f"写入后的 DynamicBone 宿主组件列表校验失败：{host_id}")
    for cleanup in cleanups:
        if verified[cleanup.component_path_id].read_typetree()["m_Enabled"] != 0:
            raise ValueError(f"写入后的 DynamicBone 禁用状态校验失败：{cleanup.component_path_id}")
    return saved, cleanups


def process_mod(input_path: Path) -> tuple[Path | None, list[Repair | DynamicBoneCleanup], list[str], int]:
    if input_path.suffix.lower() != ".zipmod":
        raise ValueError("只支持 .zipmod 文件。")
    if not input_path.is_file():
        raise FileNotFoundError(f"找不到文件：{input_path}")

    output_bytes: dict[str, bytes] = {}
    renderer_outputs: dict[str, bytes] = {}
    repairs: list[Repair | DynamicBoneCleanup] = []
    issues: list[str] = []
    read_failed = False
    bundle_count = 0

    with zipfile.ZipFile(input_path, "r") as source:
        bad_entry = source.testzip()
        if bad_entry:
            raise ValueError(f"原包 ZIP 完整性检查失败：{bad_entry}")
        entry_names = [entry.filename for entry in source.infolist()]
        if len(entry_names) != len(set(entry_names)):
            raise ValueError("原包包含重复 ZIP 条目名称，无法安全重建。")
        for entry in source.infolist():
            contents = source.read(entry.filename)
            output_bytes[entry.filename] = contents
            if entry.is_dir() or not entry.filename.lower().endswith(".unity3d"):
                continue
            bundle_count += 1
            try:
                changed, bundle_repairs, bundle_issues = analyze_bundle(contents, entry.filename)
            except Exception as exc:
                issues.append(f"Bundle {entry.filename} 读取失败：{type(exc).__name__}: {exc}")
                read_failed = True
                continue
            if changed is not None:
                renderer_outputs[entry.filename] = changed
                repairs.extend(bundle_repairs)
            issues.extend(f"{entry.filename}：{issue}" for issue in bundle_issues)

    if read_failed:
        return None, [], issues, bundle_count
    if issues:
        repairs.clear()
    else:
        output_bytes.update(renderer_outputs)
    for entry_name, contents in output_bytes.items():
        if entry_name.lower().endswith(".unity3d"):
            try:
                output_bytes[entry_name], cleanups = clean_empty_dynamic_bones(contents, entry_name)
            except Exception as exc:
                issues.append(f"Bundle {entry_name} 清理校验失败：{type(exc).__name__}: {exc}")
                return None, [], issues, bundle_count
            repairs.extend(cleanups)
    if not repairs:
        return None, [], issues, bundle_count

    output_path = unique_output_path(input_path, "_修复版_Fixed")
    with tempfile.NamedTemporaryFile(
        prefix=f".{output_path.name}.", suffix=".tmp", dir=output_path.parent, delete=False
    ) as temporary_file:
        temporary_path = Path(temporary_file.name)
    with zipfile.ZipFile(input_path, "r") as source, zipfile.ZipFile(temporary_path, "w") as target:
        for entry in source.infolist():
            target.writestr(entry, output_bytes[entry.filename])
    with zipfile.ZipFile(temporary_path, "r") as result:
        bad_entry = result.testzip()
        if bad_entry:
            temporary_path.unlink(missing_ok=True)
            raise ValueError(f"修复包完整性检查失败：{bad_entry}")
    if output_path.exists():
        output_path = unique_output_path(input_path, "_修复版_Fixed")
    temporary_path.rename(output_path)
    return output_path, repairs, issues, bundle_count


def write_report(input_path: Path, output_path: Path | None, repairs: list[Repair | DynamicBoneCleanup], issues: list[str], bundle_count: int) -> Path:
    report_path = input_path.with_name(f"{input_path.stem}_修复报告.txt")
    index = 2
    while report_path.exists():
        report_path = input_path.with_name(f"{input_path.stem}_修复报告_{index}.txt")
        index += 1
    lines = [
        f"{APP_NAME} {APP_VERSION}",
        f"输入文件：{input_path}",
        f"扫描 UnityBundle：{bundle_count}",
    ]
    if output_path:
        lines.extend(
            [
                "处理结果：已生成修复候选包。",
                f"输出文件：{output_path}",
                "修复条目：",
            ]
        )
        for repair in repairs:
            if isinstance(repair, Repair):
                lines.append(f"- {repair.bundle_name} | {repair.game_object_name} | 组件 PathID {repair.component_path_id} | Renderer {repair.renderer_path_ids}")
            else:
                lines.append(f"- {repair.bundle_name} | GameObject {repair.game_object_path_id} | 空根 DynamicBone {repair.component_path_id} 已摘除并禁用")
        if issues:
            lines.append("Renderer 诊断（本包未改动 Renderer 引用）：")
            lines.extend(f"- {issue}" for issue in issues)
        lines.append("使用前请停用或移出原包，因为修复包保留相同 MOD GUID。")
        lines.append("本工具只验证资源引用和 ZIP 完整性，最终效果需在 KK/Studio 中确认。")
    elif issues:
        lines.extend(["处理结果：发现无法安全自动修复的情况，没有生成候选包。", "诊断："])
        lines.extend(f"- {issue}" for issue in issues)
    else:
        lines.extend(
            [
                "处理结果：没有发现可安全自动修复或清理的条目，没有生成候选包。",
                "这不代表 MOD 一定没有其他类型的问题。",
            ]
        )
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    return report_path


def process_one(path_text: str) -> bool:
    input_path = Path(path_text.strip().strip('"'))
    print(f"\n检查：{input_path}")
    try:
        output_path, repairs, issues, bundle_count = process_mod(input_path)
        report_path = write_report(input_path, output_path, repairs, issues, bundle_count)
    except Exception as exc:
        print(f"失败：{type(exc).__name__}: {exc}")
        return False

    if output_path:
        print(f"已生成：{output_path}")
        print(f"修复条目：{len(repairs)}")
    elif issues:
        print("发现无法安全自动修复的条目，没有生成修复包。")
        for issue in issues:
            print(f"  - {issue}")
    else:
        print("没有发现可安全自动修复或清理的条目。")
    print(f"报告：{report_path}")
    return output_path is not None


def wait_for_enter(prompt: str) -> None:
    if sys.stdin.isatty():
        try:
            input(prompt)
        except EOFError:
            pass


def main() -> int:
    paths = sys.argv[1:]
    if not paths:
        print(f"{APP_NAME} {APP_VERSION}")
        print("把一个或多个 .zipmod 文件拖到本程序图标上即可扫描。")
        wait_for_enter("按 Enter 退出。")
        return 0
    results = [process_one(path) for path in paths]
    wait_for_enter("处理结束。按 Enter 关闭窗口。")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())

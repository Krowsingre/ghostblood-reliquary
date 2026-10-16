from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ghostblood.dependency_contract import assess_dependency_version
from ghostblood.execution_plan import build_execution_plan, queue_items_from_source
from ghostblood.profiles import default_profiles
from ghostblood.source_resolver import SourceResolver


DEFAULT_URL = "https://audiochan.com/a/0sAmEvNbTxiBiNYjgi"


def _run_split(args: Sequence[str], timeout: float = 90.0) -> tuple[int, str, str]:
    try:
        completed = subprocess.run(
            list(args),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        return 124, stdout, stderr or "command timed out"
    return completed.returncode, completed.stdout, completed.stderr


def _run_combined(args: Sequence[str]) -> tuple[int, str]:
    code, stdout, stderr = _run_split(args)
    detail = stdout
    if stderr:
        detail = detail + ("\n" if detail else "") + stderr
    return code, detail


def _version(executable: str) -> str:
    code, stdout, stderr = _run_split([executable, "--version"], timeout=20.0)
    if code != 0:
        return (stderr or stdout).strip()
    return (stdout or stderr).strip()


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run the Pass 35 live media-source acceptance probe without "
            "downloading or publishing media."
        )
    )
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--report", default="")
    args = parser.parse_args()

    gallery_dl = shutil.which("gallery-dl")
    ffprobe = shutil.which("ffprobe")
    if not gallery_dl or not ffprobe:
        missing = [
            name
            for name, value in (("gallery-dl", gallery_dl), ("ffprobe", ffprobe))
            if not value
        ]
        print("Missing required validation fixture(s): " + ", ".join(missing))
        return 2

    raw_version = _version(gallery_dl)
    compatibility = assess_dependency_version("gallery-dl", raw_version)
    if not compatibility.compatible:
        print(
            "gallery-dl does not satisfy Ghostblood's dependency contract: "
            + (compatibility.reason or raw_version)
        )
        return 3

    profiles = [profile for profile in default_profiles() if profile.id == "gallery-dl"]
    resolver = SourceResolver(
        run_capture=lambda command: _run_combined(command),
        run_capture_split=lambda command: _run_split(command),
        which_executable=lambda name: {
            "gallery-dl": gallery_dl,
            "ffprobe": ffprobe,
        }.get(name),
    )
    resolved = resolver.resolve(profiles, args.url, "audio")
    if not resolved.success:
        print("Ghostblood resolver failed: " + (resolved.error or resolved.state.value))
        return 4

    items = queue_items_from_source(resolved)
    if len(items) != 1:
        print(f"Expected one selected media item, got {len(items)}")
        return 5
    item = items[0]
    plan = build_execution_plan(
        item,
        "audio",
        "Highest",
        Path.cwd() / "pass35-validation-output",
        default_profiles(),
    )

    failures: list[str] = []
    if plan.handler != "gallery-dl":
        failures.append(f"executor drifted to {plan.handler!r}")
    if plan.profile_id != "gallery-dl":
        failures.append(f"execution profile drifted to {plan.profile_id!r}")
    if plan.target_url != args.url:
        failures.append("execution target is not the durable handler source URL")
    if plan.handler_item_index != 1:
        failures.append(
            f"expected exact gallery file range 1, got {plan.handler_item_index}"
        )
    if not plan.item_key.startswith("v2:"):
        failures.append("stable v2 item identity was not produced")
    if item.has_audio is not True or item.has_video is not False:
        failures.append(
            f"capability result was audio={item.has_audio!r}, video={item.has_video!r}"
        )

    simulate = [
        gallery_dl,
        "--no-input",
        "--simulate",
        "--range",
        str(plan.handler_item_index),
        plan.target_url,
    ]
    sim_code, sim_stdout, sim_stderr = _run_split(simulate)
    if sim_code != 0:
        detail = (sim_stderr or sim_stdout or "gallery-dl simulation failed").strip()
        failures.append("gallery-dl exact-item simulation failed: " + detail[-500:])

    report = {
        "url": args.url,
        "gallery_dl_version": compatibility.detected_version,
        "gallery_dl_minimum": compatibility.minimum_version,
        "resolver_method": resolved.method,
        "resolver_profile_id": resolved.profile_id,
        "item_count": len(items),
        "stable_item_key": plan.item_key,
        "resolved_url_is_transient_target": bool(item.resolved_url and item.resolved_url != args.url),
        "execution_handler": plan.handler,
        "execution_profile_id": plan.profile_id,
        "execution_uses_original_url": plan.target_url == args.url,
        "handler_item_index": plan.handler_item_index,
        "has_audio": item.has_audio,
        "has_video": item.has_video,
        "simulate_exit_code": sim_code,
        "success": not failures,
        "failures": failures,
    }

    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, indent=2))
    return 0 if not failures else 6


if __name__ == "__main__":
    raise SystemExit(main())

"""Write the approved model seal. This entry point is run only by the operator."""
from argparse import ArgumentParser
from datetime import datetime
import json
from pathlib import Path

from a0 import digest, require
from blind_capture import REQUIRED, SEAL, SEAL_ROOT, plan_digest, sealed_input
from blind_plan import make_blind_plan


def main():
    parser = ArgumentParser()
    for key in ("model", "inference", "evaluation", "criteria"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--extra", type=Path, nargs="+", action="append", default=[])
    parser.add_argument("--note", required=True)
    args = parser.parse_args()
    require(not SEAL.exists(), "封条已存在，拒绝覆盖")
    require(bool(args.note.strip()), "须记录本轮封存说明")
    paths = [args.model, args.inference, args.evaluation, args.criteria]
    for group in args.extra:
        paths.extend(group)
    names = []
    for path in paths:
        resolved = path.resolve()
        require(resolved.is_relative_to(SEAL_ROOT), f"封存文件须位于分项实验目录内：{path}")
        names.append(resolved.relative_to(SEAL_ROOT).as_posix())
    require(len(set(names[:4]) - REQUIRED) == 4, "模型、推理、评价、标准须为不同文件")
    files = {name: digest(sealed_input(name)) for name in sorted(set(names) | REQUIRED)}
    record = dict(status="frozen", sealed_at=datetime.now().astimezone().isoformat(),
                  note=args.note, files=files, blind_plan_sha256=plan_digest(make_blind_plan()))
    SEAL.parent.mkdir(parents=True, exist_ok=True)
    with SEAL.open("x", encoding="utf-8") as out:
        json.dump(record, out, ensure_ascii=False, indent=2)
        out.write("\n")
    print(f"已写入新封条：{SEAL}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        raise SystemExit(str(error))

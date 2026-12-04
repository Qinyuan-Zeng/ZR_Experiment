"""Second development round with a separate ledger and identical frozen slots."""
from pathlib import Path
import sys

import dev_capture as d

SOURCE = d.MANIFEST
SECOND = SOURCE.with_name("Z-V2-DEV-02")
MENU = d.ROOT/"bin/x64/Release/v2_dev_repeat/ZRFrictionCurrent.exe"


def repeat_spec():
    original = SOURCE/"protocol.json"
    spec = d.load(original)
    d.require(spec==d.definition(),"第一轮冻结点表或受保护程序有变化，请核对文件后再开第二轮")
    return {**spec,"id":SECOND.name,"repeat_of":SOURCE.name,"round":2,
            "parent_protocol_sha256":d.digest(original),
            "repeat_entry":{"python_sha256":d.digest(Path(__file__)),"menu_sha256":d.digest(MENU)}}


def main():
    spec = repeat_spec()
    d.MANIFEST = SECOND
    d.ID = SECOND.name
    d.definition = lambda: spec
    print("第二轮采集｜同一点表独立登记。")
    d.main()


if __name__=="__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已退出，采集记录已保留。")
        sys.exit(1)
    except (ValueError,OSError) as e:
        print(e)
        sys.exit(1)


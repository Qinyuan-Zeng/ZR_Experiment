"""Operator menu for the existing, hash-checked turn probe."""
from turn_probe import PROBE, ROUTES, approved, c, freeze, identifier, locked, planned, require, review, route, run


def show(name):
    slot = route(name)
    print("\n" + name + "  " + " → ".join(f"{p:,}" for p in slot["positions"]) + " pulse")
    print("两段峰速（mm/s）", *slot["speed"], "  加减速度（mm/s²）", *slot["acc"])
    table = planned(name)
    print(f"名义换向 {table[3, 0]:.3f} ms，运动结束 {table[-1, 0]:.3f} ms")


def capture(name, path):
    if not (path / "protocol.json").is_file():
        print("首次运行需冻结协议。方括号中的现场确认值可按回车采用。")
        print("依次填写保护低端、高端、停车附加余量及跟随误差（pulse），")
        print("最低平滑停减速度（pulse/ms²）、已核实的响应时间（ms）、空闲 PVT 表号（1～32）。")
        require(input("先离线冻结本路线？输入 Y 继续：").strip().upper() == "Y", "已取消")
        freeze(name)
        print("协议已保存。确认设备和本轮执行范围后，从菜单再次选择启动。")
        return
    with locked(path):
        protocol = approved(path)
        print(f"请确认 Z 轴已在 {route(name)['positions'][0]:,} pulse 停稳，程序不会自动转场。")
        print("协议", protocol["id"], "保护参数", protocol["limits"], "PVT 表号", protocol["table"])
        run(path, protocol)


def select(name):
    path = PROBE / name
    show(name)
    while True:
        choice = input("\n1 离线预览   2 冻结或启动   3 审核已完成记录   0 返回\n请选择：").strip()
        if choice == "0":
            return
        if choice == "1":
            print("时间（ms）    位置（pulse）    速度（pulse/ms）")
            for t, x, v in planned(name):
                print(f"{t:10.3f}    {x:12.3f}    {v:13.3f}")
        elif choice == "2":
            capture(name, path)
        elif choice == "3":
            with locked(path):
                protocol = approved(path)
                completed = sorted((path / "attempts").glob("*/analysis.json"))
                require(completed, "没有通过回放的工程记录")
                for i, file in enumerate(completed, 1):
                    print(i, file.parent.name, c.read(file)["state"])
                entry = input("人工核对波形及停止行为后，输入要审核的序号：").strip()
                require(entry.isdecimal() and 1 <= int(entry) <= len(completed), "审核序号无效")
                review(path, protocol, identifier(completed[int(entry) - 1].parent.name))
        else:
            print("请选择菜单中的数字。")


def main():
    while True:
        print("\n第三阶段 · 卡侧换向工程验证")
        for i, name in enumerate(ROUTES, 1):
            print(i, name, " → ".join(f"{p:,}" for p in route(name)["positions"]), "pulse")
        try:
            choice = input("选择路线，0 退出：").strip()
            if choice == "0":
                return
            require(choice.isdecimal() and 1 <= int(choice) <= len(ROUTES), "路线序号无效")
            select(ROUTES[int(choice) - 1])
        except EOFError:
            return
        except KeyboardInterrupt:
            print("\n已取消。若刚才发起过运动，请先核对批后状态。")
            return
        except (OSError, ValueError, KeyError, AssertionError) as error:
            print(f"当前操作结束：{error}")


if __name__ == "__main__":
    main()

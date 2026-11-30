"""Interactive operator entry for the second, independently ready D-EXT session."""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_ext import ID, DIR, LIMITS, CAPS, TZ, ledger, plan, require, verify, load, run
from analysis_ext import summarize


def main():
    verify()
    first=load(DIR/"S1.json")
    now=datetime.now(TZ)
    require(now.date()>datetime.fromisoformat(first["date"]).date(), "S2 跨日条件尚未满足")
    known=ledger()
    require(all(r["id"] in known for r in plan() if r["session"]==1), "S1 尚未验收齐全")
    remaining=sum(r["session"]==2 and r["id"] not in known for r in plan())
    if not remaining:
        print("S2 已验收齐全")
        return
    print(f"{ID}  跨日 S2  {now:%Y-%m-%d}  待采 {remaining} 条")
    print("空载正向 4 mm，400 mm/s²，4/5/7.5/10 mm/s，保持 6 s")
    print("位置边界、停车附加量、跟随上限、最低停车减速度及响应预算")
    print(LIMITS)
    print("测量与转场速度保护", CAPS)
    print("请确认 Z 已就绪、全程与弹簧隔离、R 固定、急停/限位/抱闸可用、停车余量及现场有人可中止。")
    require(input("确认以上条件、冻结保护和本轮 S2 范围后输入 Z-D-EXT-01 S2：").strip()==ID+" S2", "本轮未确认")
    try:
        run(2, "S2 当轮现场操作者在交互入口确认冻结协议、条件、保护及范围",
            f"cross_day: S1 {first['date']}; S2 {now.isoformat()}; frozen batch precheck evidence")
    finally:
        summarize(ledger())
    print("已验收",len(ledger()),"/ 27")


if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,KeyError,EOFError,KeyboardInterrupt) as error:
        print("D-EXT 停止",error or "操作取消")
    finally:
        input("按回车关闭窗口。")

param([string]$Configuration='Release')
$restore=@'
int restorePlanner(const fs::path& path)
{
    require(fs::is_directory(path) && !fs::exists(path/"restore.txt"), "Invalid recovery record");
    require(line("Type RESTORE to return the stationary planner to TRAP: ")=="RESTORE","Cancelled");
    auto log=createFile(path/"restore.txt");
    Recorder card(log);
    card.connect();
    Axis motor(card,log);
    const auto verify=[&](short mode) {
        const auto s=motor.feedback();
        require(s.idle() && (s.status & enableMask) && !(s.status & faultMask) &&
                !s.plus && !s.minus && s.mode==2 && s.planner==mode &&
                std::abs(s.x-16500)<=2 && std::abs(s.planX-16500)<=1 &&
                std::abs(s.error)<=2,"Recovery requires stationary 16500 pulse");
    };
    for (int i=0;i<3;++i) {
        verify(PROFILE_MODE_PVT);
        std::this_thread::sleep_for(50ms);
    }
    card.check("GTN_PrfTrap",GTN_PrfTrap(core,axis));
    verify(PROFILE_MODE_TRAP);
    card.cleanup();
    require(card.cleanupOk,"Recovery cleanup failed");
    log<<"outcome=TRAP_restored_without_motion\n";
    return 0;
}


'@
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$obj=Join-Path $root "obj/x64/$Configuration/hold_pair_pvt_r02"
$out=Join-Path $root "bin/x64/$Configuration/hold_pair_pvt_r02"
$null=New-Item -ItemType Directory -Path $obj -Force
$src=Join-Path $obj 'pair_backend.cpp'
$t=[IO.File]::ReadAllText((Join-Path $root 'src/turn_probe_diag.cpp'))
$t=$t.Replace('std::array<Knot,7> knots(const Route& r)','std::vector<Knot> knots(const Route& r)')
$t=$t.Replace('std::array<Knot,7> out{};','std::vector<Knot> out(r.apex == r.start ? 4 : 7);')
$t=$t.Replace('    leg(0,r.apex,r.v1,r.a1);','    if (r.apex == r.start) { leg(0,r.end,r.v2,r.a2); return out; }' + [Environment]::NewLine + '    leg(0,r.apex,r.v1,r.a1);')
$t=$t.Replace('std::array<double,7> t{},x{},v{};','std::vector<double> t(points.size()), x(points.size()), v(points.size());')
$t=$t.Replace('bool moved=false,turned=false;','bool moved=false,turned=(r.apex==r.start);')
$t=$t.Replace('durationMs + 600','durationMs + (std::string(role) == "terminal_hold" ? 1800 : 600)')
$t=$t.Replace('int wmain(int argc,wchar_t** argv)','int original_d01_entry(int argc,wchar_t** argv)')
[IO.File]::WriteAllText($src,$t,[Text.UTF8Encoding]::new($true))
$source=Join-Path $obj 'hold_pair_pvt.cpp'
$t=[IO.File]::ReadAllText((Join-Path $root 'src/turn_probe_variants.cpp'))
$t=[regex]::Replace($t,'(?s)constexpr std::array<Route, 3> variants\{\{.*?\}\};',@"
constexpr std::array<Route,4> variants{{
    {"DP",11500,11500,16500,12,12,400,400,3000},
    {"CP",21500,11500,16500,38,12,600,400,3000},
    {"DN",21500,21500,16500,12,12,400,400,3000},
    {"CN",11500,21500,16500,38,12,600,400,3000},
}};
"@)
$t=$t.Replace('#define wmain original_d01_entry','').Replace('#undef wmain','').Replace('#include "turn_probe_diag.cpp"','#include "pair_backend.cpp"')
$t=$t.Replace('double low = 16990, high = 18010;', 'double low = 10490, high = 21510;')
$t=$t.Replace('motor.setTrap(route.start,2,400','motor.setTrap(route.start,2,20')
$t=$t.Replace('route.start,4,nullptr,"transfer"','route.start,std::abs(start.x-route.start)/2000+3,nullptr,"transfer"')
$t=$t.Replace('int wmain(int argc,wchar_t** argv)', $restore + 'int wmain(int argc,wchar_t** argv)')
$t=$t.Replace('        require(argc>=3,', ('        if (argc==3 && std::wstring(argv[1])==L"--restore") return restorePlanner(fs::path(argv[2]));' + [Environment]::NewLine + '        require(argc>=3,'))
[IO.File]::WriteAllText($source,$t,[Text.UTF8Encoding]::new($true))
$m='E:/VS Program Files/Microsoft Visual Studio/2022/Professional/MSBuild/Current/Bin/MSBuild.exe'
& $m (Join-Path $root 'ZRFrictionCurrent.vcxproj') /nologo /v:minimal /m:1 "/p:Configuration=$Configuration;Platform=x64;EntryPoint=turn_probe_diag" "/p:OutDir=$out\" "/p:IntDir=$obj\" "/p:CloseoutPvtSource=$source"
exit $LASTEXITCODE

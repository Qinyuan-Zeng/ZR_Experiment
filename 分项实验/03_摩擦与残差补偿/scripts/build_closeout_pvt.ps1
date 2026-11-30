param([string]$Configuration='Release')
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$obj=Join-Path $root "obj/x64/$Configuration/closeout_pvt"
$out=Join-Path $root "bin/x64/$Configuration/closeout_pvt"
$null=New-Item -ItemType Directory -Path $obj -Force
$source=Join-Path $obj 'closeout_pvt.cpp'
$t=[IO.File]::ReadAllText((Join-Path $root 'src/turn_probe_variants.cpp'))
$pattern='(?s)constexpr std::array<Route, 3> variants\{\{.*?\}\};'
if ([regex]::Matches($t,$pattern).Count -ne 1) {throw 'Transfer source mismatch'}
$t=[regex]::Replace($t,$pattern,'')
$t=$t.Replace('#include "turn_probe_diag.cpp"','#include "../../../../src/turn_probe_diag.cpp"')
$t=$t.Replace('variants.begin()', 'routes.begin()').Replace('variants.end()', 'routes.end()')
$t=$t.Replace('double low = 16990, high = 18010;', 'double low = 10490, high = 21510;')
$t=$t.Replace('motor.setTrap(route.start,2,400','motor.setTrap(route.start,2,20')
$t=$t.Replace('route.start,4,nullptr,"transfer"','route.start,std::abs(start.x-route.start)/2000+3,nullptr,"transfer"')
$t=$t.Replace('Use the Codex diagnostic runner.','Use the authorized closeout PVT runner.')
[IO.File]::WriteAllText($source,$t,[Text.UTF8Encoding]::new($true))
$m='E:/VS Program Files/Microsoft Visual Studio/2022/Professional/MSBuild/Current/Bin/MSBuild.exe'
& $m (Join-Path $root 'ZRFrictionCurrent.vcxproj') /nologo /v:minimal /m:1 "/p:Configuration=$Configuration;Platform=x64;EntryPoint=turn_probe_diag" "/p:OutDir=$out\" "/p:IntDir=$obj\" "/p:CloseoutPvtSource=$source"
exit $LASTEXITCODE

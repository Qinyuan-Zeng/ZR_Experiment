param([string]$Configuration='Release')
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$obj=Join-Path $root "obj/x64/$Configuration/supplement_s02"
$out=Join-Path $root "bin/x64/$Configuration/supplement_s02"
$null=New-Item -ItemType Directory -Path $obj -Force
$source=Join-Path $obj 'closeout_capture_s02.cpp'
$text=[IO.File]::ReadAllText((Join-Path $root 'src/closeout_capture.cpp'))
function Replace-One([string]$Old,[string]$New) {
 if ([regex]::Matches($script:text,[regex]::Escape($Old)).Count -ne 1) {throw "Unexpected S01 source: $Old"}
 $script:text=$script:text.Replace($Old,$New)
}
Replace-One 'auto request = trap;' ('TTrapPrm request{};'+[Environment]::NewLine+'        request.acc = acc * pulsePerMm / 1e6;')
Replace-One '        require(accelerationMatches(acc * pulsePerMm / 1e6, trap.acc, tickNs) &&' @"
        log << role << "_independent_acc_requested=" << request.acc << '\n'
            << role << "_independent_dec_requested=" << request.dec << '\n'
            << role << "_independent_acc_readback=" << trap.acc << '\n'
            << role << "_independent_dec_readback=" << trap.dec << '\n'
            << role << "_independent_smooth_readback=" << trap.smoothTime << '\n'
            << role << "_independent_start_vel_readback=" << trap.velStart << '\n';
        require(accelerationMatches(request.acc, trap.acc, tickNs) &&
"@
Replace-One 'long target, int durationMs, const char* role)' 'long target, int durationMs, const char* role, int extraMs = 600)'
Replace-One 'durationMs + 600' 'durationMs + extraMs'
Replace-One 'step.hold, (role + "_hold").c_str());' 'step.hold, (role + "_hold").c_str(), t.id == "SA-R2-V40-D400" ? 1200 : 600);'
[IO.File]::WriteAllText($source,$text,[Text.UTF8Encoding]::new($true))
$m='E:/VS Program Files/Microsoft Visual Studio/2022/Professional/MSBuild/Current/Bin/MSBuild.exe'
& $m (Join-Path $root 'ZRFrictionCurrent.vcxproj') /nologo /v:minimal /m:1 "/p:Configuration=$Configuration;Platform=x64;EntryPoint=supplement_scan" "/p:OutDir=$out\" "/p:IntDir=$obj\" "/p:CloseoutCaptureSource=$source"
exit $LASTEXITCODE

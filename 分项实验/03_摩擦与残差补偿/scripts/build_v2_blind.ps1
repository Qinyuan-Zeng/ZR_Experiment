param([string]$MSBuild)
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
if (!$MSBuild) {
    $where=Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Microsoft Visual Studio\Installer\vswhere.exe'
    $MSBuild=& $where -latest -products '*' -find 'MSBuild\Current\Bin\MSBuild.exe' | Select-Object -First 1
}
if (!$MSBuild) { throw 'VS 2022 MSBuild not found' }

function Build-DevelopmentEntry($entry,$override,$source,$target) {
    $intermediate = "obj\x64\Release\$target-$PID\"
    $argsList=@((Join-Path $root 'ZRFrictionCurrent.vcxproj'),'/nologo','/m:1','/v:minimal',
        '/p:Configuration=Release','/p:Platform=x64',"/p:EntryPoint=$entry",
        "/p:$override=src\$source","/p:OutDir=bin\x64\Release\$target\", "/p:IntDir=$intermediate")
    if (Get-Process -Name ZRFrictionCurrent -ErrorAction SilentlyContinue) {
        throw 'ZRFrictionCurrent.exe is running. Close it before building v2_blind_menu.'
    }
    & $MSBuild @argsList
    if ($LASTEXITCODE -ne 0) { throw "Build failed for $target" }
}

Build-DevelopmentEntry 'e_scan' 'CloseoutCaptureSource' 'v2_blind_menu.cpp' 'v2_blind_menu'

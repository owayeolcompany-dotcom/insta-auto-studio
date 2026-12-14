$ErrorActionPreference = 'Stop'
$progDir = $PSScriptRoot
$rootDir = Split-Path -Parent $progDir
$mainPy = Join-Path $progDir 'main.py'
$icoPath = Join-Path $progDir 'assets\app_icon.ico'
$pythonwExe = $env:IAS_PYTHONW_EXE

if ([string]::IsNullOrWhiteSpace($pythonwExe) -or -not (Test-Path $pythonwExe)) {
    throw "유효한 pythonw.exe 경로가 없습니다: $pythonwExe"
}
if (-not (Test-Path $mainPy)) {
    throw "main.py를 찾을 수 없습니다: $mainPy"
}

$ws = New-Object -ComObject WScript.Shell
$desk = [Environment]::GetFolderPath('Desktop')
$targets = @(
    (Join-Path $desk '인스타 오토 스튜디오.lnk'),
    (Join-Path $rootDir '인스타 오토 스튜디오.lnk')
)
$expectedArgs = '"' + $mainPy + '"'

foreach ($lnkPath in $targets) {
    $sc = $ws.CreateShortcut($lnkPath)
    $sc.TargetPath = $pythonwExe
    $sc.Arguments = $expectedArgs
    $sc.WorkingDirectory = $progDir
    if (Test-Path $icoPath) {
        $sc.IconLocation = "$icoPath,0"
    }
    $sc.Description = '인스타 오토 스튜디오 (검은 창·VS Code 없이 바로 실행)'
    $sc.Save()

    $verify = $ws.CreateShortcut($lnkPath)
    if ($verify.TargetPath -ne $pythonwExe) {
        throw "바로가기 TargetPath 불일치($lnkPath): $($verify.TargetPath) != $pythonwExe"
    }
    if ($verify.Arguments -ne $expectedArgs) {
        throw "바로가기 Arguments 불일치($lnkPath): $($verify.Arguments) != $expectedArgs"
    }
    if ($verify.WorkingDirectory -ne $progDir) {
        throw "바로가기 WorkingDirectory 불일치($lnkPath): $($verify.WorkingDirectory) != $progDir"
    }
    Write-Output ("VERIFIED:" + $lnkPath)
}

param([string[]]$Cut = @('ambiguity', 'batch-merge', 'error-unchanged'))

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$demos = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$work = Join-Path $demos '.build'
$ffmpeg = if ($env:HYPERFRAMES_FFMPEG_PATH) { $env:HYPERFRAMES_FFMPEG_PATH } else { 'ffmpeg' }
New-Item -ItemType Directory -Force -Path $work | Out-Null

foreach ($name in $Cut) {
    if ($name -notin @('ambiguity', 'batch-merge', 'error-unchanged')) { throw "Unknown cut $name" }
    $edit = Get-Content -LiteralPath (Join-Path $demos "source/$name.edit.json") -Raw -Encoding utf8 | ConvertFrom-Json
    $inputArgs = @()
    $filters = @()
    $labels = ''
    $start = 0
    for ($position = 0; $position -lt $edit.beats.Count; $position++) {
        $beat = $edit.beats[$position]
        $voiceFile = Join-Path $work "$name-voice-$position.wav"
        $speaker = [System.Speech.Synthesis.SpeechSynthesizer]::new()
        try {
            $speaker.SelectVoice('Microsoft Zira Desktop')
            $speaker.SetOutputToWaveFile($voiceFile)
            $speaker.Speak($beat.caption)
        } finally {
            $speaker.Dispose()
        }
        $length = [double](& ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 $voiceFile)
        if ($LASTEXITCODE -ne 0 -or $length -gt ($beat.seconds - 1.2) -or $length -lt 0.25) {
            throw "Narration does not fit beat $($position + 1) of $name"
        }
        $offset = 1000 * $start + 500
        $inputArgs += @('-i', $voiceFile)
        $filters += "[$($position):a]aresample=48000,adelay=$($offset):all=1[a$position]"
        $labels += "[a$position]"
        $start += $beat.seconds
    }
    $filters += "${labels}amix=inputs=$($edit.beats.Count):normalize=0,loudnorm=I=-17:TP=-1.5:LRA=8,apad=whole_dur=$start[out]"
    $output = Join-Path $work "$name-narration.wav"
    & $ffmpeg -hide_banner -loglevel error -y @inputArgs -filter_complex ($filters -join ';') -map '[out]' -t $start -ar 48000 $output
    if ($LASTEXITCODE -ne 0) { throw "Narration mix failed for $name" }
    "Narration ready for $name"
}

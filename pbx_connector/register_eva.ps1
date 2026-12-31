# Makes the hidden Windows voice "Microsoft Eva" usable by the computer phone (computer_phone.py).
# Eva's files ship with Windows, but Windows doesn't list her. This registers her for YOUR user
# only (HKCU\SOFTWARE\OmniConnect), so no admin rights are needed and the system isn't changed.
#
# Run once per PC, in the pbx_connector folder:   powershell -ExecutionPolicy Bypass -File register_eva.ps1
# To undo:   Remove-Item -Recurse "HKCU:\SOFTWARE\OmniConnect\Voices"

$files = "C:\Windows\Speech_OneCore\Engines\TTS\en-US"
if (-not (Test-Path "$files\M1033Eva.INI")) {
    Write-Host "Eva's voice files aren't on this PC ($files). The computer phone will use Kokoro instead."
    exit 1
}

$token = "HKCU:\SOFTWARE\OmniConnect\Voices\Tokens\MSTTS_V110_enUS_EvaM"
New-Item -Path "$token\Attributes" -Force | Out-Null
$name = "Microsoft Eva - English (United States)"
Set-ItemProperty $token -Name "(default)"    -Value $name
Set-ItemProperty $token -Name "409"          -Value $name
Set-ItemProperty $token -Name "CLSID"        -Value "{179F3D56-1B0B-42B2-A962-59B7EF59FE1B}"  # Windows' OneCore voice engine
Set-ItemProperty $token -Name "LangDataPath" -Value "$files\MSTTSLocenUS.dat"
Set-ItemProperty $token -Name "VoicePath"    -Value "$files\M1033Eva"
$attributes = @{ Age = "Adult"; Gender = "Female"; Language = "409"; Name = "Microsoft Eva";
                 Vendor = "Microsoft"; Version = "11.0"; DataVersion = "11.0.2013.1022" }
foreach ($item in $attributes.GetEnumerator()) { Set-ItemProperty "$token\Attributes" -Name $item.Key -Value $item.Value }

$voice = New-Object -ComObject SAPI.SpVoice
$category = New-Object -ComObject SAPI.SpObjectTokenCategory
$category.SetId("HKEY_CURRENT_USER\SOFTWARE\OmniConnect\Voices", $false)
$voice.Voice = $category.EnumerateTokens() | Select-Object -First 1
Write-Host "Eva is registered. Listen..."
[void]$voice.Speak("Hello! This is Eva. I'm ready for your test calls.")

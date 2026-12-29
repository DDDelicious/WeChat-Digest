# Windows PowerShell 5.1. No consent prompts, settings changes or notification removal.
param(
    [ValidateSet('Status', 'TestMarker', 'Watch')]
    [string]$Mode = 'Status',
    [ValidateRange(1, 60)][int]$Interval = 5,
    [int]$OwnerId = 0
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

function Write-Frame($Value) {
    [Console]::WriteLine((ConvertTo-Json -InputObject $Value -Depth 4 -Compress))
}

try {
    if ($Mode -eq 'Watch' -and ($OwnerId -le 0 -or ![Console]::IsOutputRedirected)) {
        Write-Frame @{error='private_pipe_required'}
        exit 2
    }
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $listener = [Windows.UI.Notifications.Management.UserNotificationListener,Windows.UI.Notifications,ContentType=WindowsRuntime]::Current
    $kind = [Windows.UI.Notifications.NotificationKinds,Windows.UI.Notifications,ContentType=WindowsRuntime]::Toast
    $notification = [Windows.UI.Notifications.UserNotification,Windows.UI.Notifications,ContentType=WindowsRuntime]
    $vector = [System.Collections.Generic.IReadOnlyList`1].MakeGenericType($notification)
    $method = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
    $asTask = $method.MakeGenericMethod($vector)
    $names = @('WeChat', 'Weixin', ([string][char]0x5fae + [char]0x4fe1))
    $since = [DateTimeOffset]::UtcNow
    do {
        if ($Mode -eq 'Watch' -and !(Get-Process -Id $OwnerId -ErrorAction SilentlyContinue)) { exit 0 }
        if ($listener.GetAccessStatus().ToString() -ne 'Allowed') {
            Write-Frame @{error='permission'}
            exit 2
        }
        $task = $asTask.Invoke($null, @($listener.GetNotificationsAsync($kind)))
        if (!$task.Wait(8000)) { throw 'timeout' }
        $count = 0
        $found = $false
        $rows = @()
        foreach ($entry in $task.Result) {
            if (!$entry.AppInfo -or $entry.AppInfo.DisplayInfo.DisplayName -notin $names) { continue }
            $count++
            if ($Mode -eq 'Status') { continue }
            $created = [DateTimeOffset]$entry.CreationTime
            if ($Mode -eq 'Watch' -and $created -lt $since) { continue }
            $binding = $entry.Notification.Visual.GetBinding('ToastGeneric')
            if (!$binding) { continue }
            $parts = @($binding.GetTextElements() | ForEach-Object { $_.Text })
            if ($Mode -eq 'TestMarker') {
                if (($parts -join ' ').Contains('WD-1229-TEST')) { $found = $true }
                continue
            }
            if ($parts.Count -lt 2) { continue }
            $rows += @{id=[string]$entry.Id; time=$created.ToUnixTimeMilliseconds()
                title=$parts[0]; body=($parts[1..($parts.Count-1)] -join "`n")}
        }
        if ($Mode -eq 'Watch') {
            Write-Frame @{count=$count; rows=$rows}
            Start-Sleep -Seconds $Interval
        } elseif ($Mode -eq 'TestMarker') {
            Write-Frame @{count=$count; matched=$found}
        } else {
            Write-Frame @{count=$count; access='allowed'}
        }
    } while ($Mode -eq 'Watch')
} catch {
    # Never forward exception messages: a driver error could include personal text.
    Write-Frame @{error='unavailable'}
    exit 1
}

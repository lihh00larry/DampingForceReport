#requires -Version 5.1
<#
  DLP Local Decrypt Agent 0.2.0
  Listens only on 127.0.0.1 and converts encrypted Excel through local
  Microsoft Excel or WPS COM automation. No administrator rights are needed.
#>
param(
    [int]$Port = 5123,
    [switch]$UseWps
)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$script:AgentVersion = "0.2.0"
$script:ExcelApp = $null
$script:EngineName = ""
$script:CorsHeaders = @(
    "Access-Control-Allow-Origin: *",
    "Access-Control-Allow-Methods: GET,POST,OPTIONS",
    "Access-Control-Allow-Headers: *",
    "Access-Control-Expose-Headers: X-File-Name-B64,X-Agent-Version",
    "Access-Control-Allow-Private-Network: true",
    "Access-Control-Max-Age: 600"
)

function Get-ExcelApp {
    if ($null -ne $script:ExcelApp) {
        try { $null = $script:ExcelApp.Version; return $script:ExcelApp } catch { $script:ExcelApp = $null }
    }
    $candidates = if ($UseWps) {
        @(@("Ket.Application", "wps"), @("ET.Application", "wps"), @("Excel.Application", "excel"))
    } else {
        @(@("Excel.Application", "excel"), @("Ket.Application", "wps"), @("ET.Application", "wps"))
    }
    foreach ($c in $candidates) {
        try {
            $app = New-Object -ComObject $c[0]
            $script:ExcelApp = $app
            $script:EngineName = $c[1]
            return $app
        } catch {}
    }
    throw "No usable Excel / WPS COM component found. Please install Excel or WPS Spreadsheets."
}

function Convert-ToPlain([byte[]]$Bytes, [string]$Name) {
    $ext = [System.IO.Path]::GetExtension($Name)
    if (-not $ext) { $ext = ".xls" }
    $dir = Join-Path $env:TEMP "po_review_agent"
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    $tag = [Guid]::NewGuid().ToString("N")
    $src = Join-Path $dir ("in_{0}{1}" -f $tag, $ext)
    $dst = Join-Path $dir ("out_{0}{1}" -f $tag, $ext)
    [System.IO.File]::WriteAllBytes($src, $Bytes)
    try {
        $app = Get-ExcelApp
        try { $app.Visible = $false } catch {}
        try { $app.DisplayAlerts = $false } catch {}
        $wb = $app.Workbooks.Open($src, 0, $true)
        try {
            $wb.SaveCopyAs($dst)
        } finally {
            $wb.Close($false)
        }
        $out = [System.IO.File]::ReadAllBytes($dst)
        if ($out.Length -lt 8) { throw "empty workbook produced" }
        $isOle = ($out[0] -eq 0xD0 -and $out[1] -eq 0xCF -and $out[2] -eq 0x11 -and $out[3] -eq 0xE0)
        $isZip = ($out[0] -eq 0x50 -and $out[1] -eq 0x4B -and $out[2] -eq 0x03 -and $out[3] -eq 0x04)
        if (-not ($isOle -or $isZip)) {
            throw "unexpected output format (not a valid .xls/.xlsx)"
        }
        return $out
    } finally {
        Remove-Item $src -Force -ErrorAction SilentlyContinue
        Remove-Item $dst -Force -ErrorAction SilentlyContinue
    }
}

function Open-WithShell([byte[]]$Bytes, [string]$Name) {
    $ext = [System.IO.Path]::GetExtension($Name)
    if (-not $ext) { $ext = ".xlsx" }
    $dir = Join-Path $env:TEMP "po_review_agent\open"
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    $safe = [System.IO.Path]::GetFileNameWithoutExtension($Name)
    if (-not $safe) { $safe = "workbook" }
    foreach ($ch in [System.IO.Path]::GetInvalidFileNameChars()) {
        $safe = $safe.Replace([string]$ch, "_")
    }
    $tag = [Guid]::NewGuid().ToString("N").Substring(0, 8)
    $path = Join-Path $dir ("{0}_{1}{2}" -f $safe, $tag, $ext)
    [System.IO.File]::WriteAllBytes($path, $Bytes)
    Start-Process -FilePath $path | Out-Null
    return $path
}

function ConvertTo-JsonString([string]$Value) {
    if ($null -eq $Value) { return '""' }
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.Append('"')
    foreach ($ch in $Value.ToCharArray()) {
        switch ($ch) {
            '"'  { [void]$sb.Append('\"') }
            '\'  { [void]$sb.Append('\\') }
            "`b" { [void]$sb.Append('\b') }
            "`f" { [void]$sb.Append('\f') }
            "`n" { [void]$sb.Append('\n') }
            "`r" { [void]$sb.Append('\r') }
            "`t" { [void]$sb.Append('\t') }
            default {
                if ([int][char]$ch -lt 32) {
                    [void]$sb.Append(('\u{0:x4}' -f [int][char]$ch))
                } else {
                    [void]$sb.Append($ch)
                }
            }
        }
    }
    [void]$sb.Append('"')
    return $sb.ToString()
}

function Send-Response($stream, [int]$Status, [string]$Reason, [byte[]]$Body, [string[]]$ExtraHeaders) {
    if ($null -eq $Body) { $Body = New-Object byte[] 0 }
    $head = New-Object System.Collections.Generic.List[string]
    $head.Add("HTTP/1.1 $Status $Reason")
    foreach ($h in $script:CorsHeaders) { $head.Add($h) }
    if ($ExtraHeaders) { foreach ($h in $ExtraHeaders) { $head.Add($h) } }
    $head.Add("Content-Length: $($Body.Length)")
    $head.Add("Connection: close")
    $head.Add("")
    $head.Add("")
    $headBytes = [System.Text.Encoding]::ASCII.GetBytes(($head -join "`r`n"))
    $stream.Write($headBytes, 0, $headBytes.Length)
    if ($Body.Length -gt 0) { $stream.Write($Body, 0, $Body.Length) }
    $stream.Flush()
}

function Send-Json($stream, [int]$Status, [string]$Reason, [string]$Json) {
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($Json)
    Send-Response $stream $Status $Reason $bytes @("Content-Type: application/json; charset=utf-8")
}

function Send-Error($stream, [int]$Status, [string]$Reason, [string]$Message) {
    $json = '{"ok":false,"error":' + (ConvertTo-JsonString $Message) + '}'
    Send-Json $stream $Status $Reason $json
}

function Read-HeaderBlock($stream) {
    $buf = New-Object System.Collections.Generic.List[byte]
    $one = New-Object byte[] 1
    while ($true) {
        $n = $stream.Read($one, 0, 1)
        if ($n -le 0) { return $null }
        $buf.Add($one[0])
        $c = $buf.Count
        if ($c -ge 4 -and
            $buf[$c - 4] -eq 13 -and $buf[$c - 3] -eq 10 -and
            $buf[$c - 2] -eq 13 -and $buf[$c - 1] -eq 10) { break }
        if ($c -gt 131072) { return $null }
    }
    return [System.Text.Encoding]::ASCII.GetString($buf.ToArray())
}

function Handle-Client($client) {
    $stream = $client.GetStream()
    $client.ReceiveTimeout = 180000
    $headerText = Read-HeaderBlock $stream
    if ($null -eq $headerText) { return }
    $lines = $headerText -split "`r`n"
    $parts = $lines[0] -split " "
    if ($parts.Count -lt 2) { return }
    $method = $parts[0].ToUpperInvariant()
    $path = ($parts[1] -split "\?")[0]
    $headers = @{}
    for ($i = 1; $i -lt $lines.Count; $i++) {
        $ln = $lines[$i]
        if (-not $ln) { continue }
        $idx = $ln.IndexOf(":")
        if ($idx -gt 0) {
            $headers[$ln.Substring(0, $idx).Trim().ToLowerInvariant()] = $ln.Substring($idx + 1).Trim()
        }
    }
    if ($method -eq "OPTIONS") {
        Send-Response $stream 204 "No Content" $null $null
        return
    }
    if ($method -eq "GET" -and $path -eq "/ping") {
        $engine = if ($script:EngineName) { $script:EngineName } else { "unknown" }
        Send-Json $stream 200 "OK" ('{"ok":true,"app":"damping-local-agent","version":"' + $script:AgentVersion + '","engine":"' + $engine + '"}')
        return
    }
    if ($method -eq "POST" -and $path -eq "/convert") {
        $len = 0
        if ($headers.ContainsKey("content-length")) {
            [int]::TryParse($headers["content-length"], [ref]$len) | Out-Null
        }
        if ($len -le 0) { Send-Error $stream 400 "Bad Request" "missing body"; return }
        $body = New-Object byte[] $len
        $read = 0
        while ($read -lt $len) {
            $n = $stream.Read($body, $read, $len - $read)
            if ($n -le 0) { break }
            $read += $n
        }
        if ($read -lt $len) { Send-Error $stream 400 "Bad Request" "incomplete body"; return }
        $name = "book.xls"
        if ($headers.ContainsKey("x-file-name-b64")) {
            try {
                $name = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($headers["x-file-name-b64"]))
            } catch {}
        }
        try {
            Write-Host ("[decrypt-agent] convert: {0} ({1} bytes)" -f $name, $len)
            $out = Convert-ToPlain $body $name
            Write-Host ("[decrypt-agent] ok: {0} -> {1} bytes" -f $name, $out.Length)
            $nameB64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($name))
            Send-Response $stream 200 "OK" $out @(
                "Content-Type: application/octet-stream",
                "X-File-Name-B64: $nameB64",
                "X-Agent-Version: $($script:AgentVersion)"
            )
        } catch {
            Write-Host ("[decrypt-agent] fail: {0} -> {1}" -f $name, $_.Exception.Message)
            Send-Error $stream 500 "Internal Server Error" $_.Exception.Message
        }
        return
    }
    if ($method -eq "POST" -and $path -eq "/open") {
        $len = 0
        if ($headers.ContainsKey("content-length")) {
            [int]::TryParse($headers["content-length"], [ref]$len) | Out-Null
        }
        if ($len -le 0) { Send-Error $stream 400 "Bad Request" "missing body"; return }
        $body = New-Object byte[] $len
        $read = 0
        while ($read -lt $len) {
            $n = $stream.Read($body, $read, $len - $read)
            if ($n -le 0) { break }
            $read += $n
        }
        if ($read -lt $len) { Send-Error $stream 400 "Bad Request" "incomplete body"; return }
        $name = "book.xlsx"
        if ($headers.ContainsKey("x-file-name-b64")) {
            try {
                $name = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($headers["x-file-name-b64"]))
            } catch {}
        }
        try {
            $path = Open-WithShell $body $name
            Write-Host ("[decrypt-agent] open: {0} -> {1}" -f $name, $path)
            Send-Json $stream 200 "OK" '{"ok":true}'
        } catch {
            Send-Error $stream 500 "Internal Server Error" $_.Exception.Message
        }
        return
    }
    Send-Error $stream 404 "Not Found" "unknown endpoint"
}

$listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $Port)
try {
    $listener.Start()
} catch {
    Write-Host ("[decrypt-agent] cannot listen on 127.0.0.1:{0} - {1}" -f $Port, $_.Exception.Message)
    exit 1
}

Write-Host "=================================================="
Write-Host " damping force local decrypt agent is running"
Write-Host (" address: http://127.0.0.1:{0}" -f $Port)
Write-Host " keep this window open while using the web app."
Write-Host " press Ctrl+C to stop."
Write-Host "=================================================="

try {
    while ($true) {
        $client = $listener.AcceptTcpClient()
        try { Handle-Client $client }
        catch { Write-Host ("[decrypt-agent] error: {0}" -f $_.Exception.Message) }
        finally { try { $client.Close() } catch {} }
    }
} finally {
    $listener.Stop()
    if ($null -ne $script:ExcelApp) {
        try { $script:ExcelApp.Quit() } catch {}
        try { [System.Runtime.InteropServices.Marshal]::ReleaseComObject($script:ExcelApp) | Out-Null } catch {}
    }
}

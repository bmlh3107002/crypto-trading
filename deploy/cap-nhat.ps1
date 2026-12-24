# Cài lần đầu / cập nhật Crypto Trading trên Windows (OPS-02).
#
#   .\cap-nhat.ps1                    # lên commit mới nhất của develop mà CI đã XANH
#   .\cap-nhat.ps1 -Ref <sha 40 ký tự>  # lên (hoặc quay về) đúng một commit — cũng phải CI xanh
#   .\cap-nhat.ps1 -DoiMatKhau        # đặt lại mật khẩu Dashboard
#
# Script làm, theo thứ tự (dừng ngay ở bước lỗi, không làm tiếp):
#   1. Kiểm Docker đang chạy.
#   2. Chưa có .env → tạo với mật khẩu DB NGẪU NHIÊN, CT_BINANCE_ENV=TESTNET (không bao giờ tự đặt
#      MAINNET). Đã có → giữ nguyên, chỉ thêm biến còn thiếu.
#   3. Chọn commit: chỉ nhận commit mà workflow CI báo success trên GitHub.
#   4. Tải docker-compose.yml của ĐÚNG commit đó (bản cũ giữ ở docker-compose.yml.cu).
#   5. Hệ thống đang chạy → sao lưu ngay trước khi cập nhật (lỗi → dừng, trừ khi -BoQuaSaoLuu).
#   6. Build image từ GitHub theo commit; chưa có mật khẩu Dashboard → hỏi 2 lần (không hiện ra
#      màn hình), băm trong container (mật khẩu qua stdin, không qua tham số / biến môi trường).
#   7. Tạo thư mục sao lưu trên máy (nếu chưa có), ghi CT_REF vào .env, `docker compose up -d`,
#      chờ backend healthy. Sau đó chạy phần canh app (nhóm riêng, docker-compose.canh-app.yml):
#      app dừng thì nó nhắn Telegram. Phần này lỗi thì chỉ cảnh báo, không làm hỏng lần cập nhật.
# Không in mật khẩu / bí mật nào ra màn hình.
# File này lưu UTF-8 CÓ BOM: Windows PowerShell 5.1 đọc file không BOM theo bảng mã ANSI → hỏng
# chữ tiếng Việt (test kiểm).
[CmdletBinding()]
param(
    [ValidatePattern('^[0-9a-f]{40}$')][string]$Ref = "",
    [switch]$BoQuaSaoLuu,
    [switch]$DoiMatKhau
)
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$Repo = "bmlh3107002/crypto-trading"
$Branch = "develop"
$Api = "https://api.github.com/repos/$Repo"
$Headers = @{ "User-Agent" = "crypto-trading-deploy"; "Accept" = "application/vnd.github+json" }
$Utf8 = New-Object System.Text.UTF8Encoding($false)  # .env KHÔNG có BOM (compose đọc sai biến đầu)
$EnvFile = Join-Path $PSScriptRoot ".env"

function Step([string]$m) { Write-Host "== $m" -ForegroundColor Cyan }
function Fail([string]$m) { Write-Host "LỖI: $m" -ForegroundColor Red; exit 1 }

function Read-EnvLines { if (Test-Path -LiteralPath $EnvFile) { @([IO.File]::ReadAllLines($EnvFile, $Utf8)) } else { @() } }
function Get-EnvValue([string]$name) {
    foreach ($l in Read-EnvLines) { if ($l -match "^$name=(.*)$") { return $Matches[1] } }
    return $null
}
function Set-EnvValue([string]$name, [string]$value) {
    $lines = [Collections.Generic.List[string]]::new()
    $found = $false
    foreach ($l in Read-EnvLines) {
        if ($l -match "^$name=") { $lines.Add("$name=$value"); $found = $true } else { $lines.Add($l) }
    }
    if (-not $found) { $lines.Add("$name=$value") }
    [IO.File]::WriteAllLines($EnvFile, $lines, $Utf8)
}
function New-Secret {
    $b = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    ($b | ForEach-Object { $_.ToString("x2") }) -join ""
}
# PowerShell 5.1: chuyển hướng stderr của lệnh ngoài (2>&1, *>) khi ErrorActionPreference=Stop
# làm script DỪNG NHẦM (coi dòng stderr là lỗi) → mọi lệnh docker cần chuyển hướng đi qua đây.
function Invoke-DockerQuiet {
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    try { $out = & docker @args 2>&1 | ForEach-Object { "$_" } } finally { $ErrorActionPreference = $prev }
    return [pscustomobject]@{ Code = $LASTEXITCODE; Lines = @($out) }
}
function Invoke-Docker {
    & docker @args
    if ($LASTEXITCODE -ne 0) { Fail "docker $($args -join ' ') (mã $LASTEXITCODE)" }
}

# --- 1. Docker ------------------------------------------------------------------------------------
Step "Kiểm Docker"
if ((Invoke-DockerQuiet info).Code -ne 0) { Fail "Docker chưa chạy. Mở Docker Desktop, đợi 'running' rồi chạy lại." }

# --- 2. .env --------------------------------------------------------------------------------------
Step "Kiểm .env"
if (-not (Test-Path -LiteralPath $EnvFile)) {
    $lines = @(
        "# Tạo bởi cap-nhat.ps1. KHÔNG gửi file này cho ai, không đưa lên mạng.",
        "CT_DB_PASSWORD=$(New-Secret)",
        "CT_BINANCE_ENV=TESTNET",
        "CT_PUBLIC_URL=http://localhost:8090",
        "CT_DASHBOARD_PORT=8090",
        "CT_BACKUP_DIR=./backups",
        "CT_BACKUP_INTERVAL_HOURS=24",
        "CT_BACKUP_KEEP=14",
        "CT_LOG_LEVEL=INFO"
    )
    [IO.File]::WriteAllLines($EnvFile, $lines, $Utf8)
    Write-Host "Đã tạo .env (mật khẩu DB ngẫu nhiên, TESTNET). Không in bí mật ra màn hình."
}
foreach ($req in "CT_DB_PASSWORD", "CT_BINANCE_ENV") {
    if (-not (Get-EnvValue $req)) { Fail "Thiếu $req trong .env" }
}
if ((Get-EnvValue "CT_BINANCE_ENV") -eq "MAINNET") {
    Write-Host "CẢNH BÁO: .env đang đặt MAINNET (tài khoản Binance THẬT)." -ForegroundColor Yellow
}

# --- 3. Chọn commit CI xanh -------------------------------------------------------------------------
Step "Chọn commit đã qua CI"
try {
    if ($Ref) {
        $runs = Invoke-RestMethod -Headers $Headers -Uri "$Api/actions/workflows/ci.yml/runs?head_sha=$Ref&status=success&per_page=1"
    } else {
        $runs = Invoke-RestMethod -Headers $Headers -Uri "$Api/actions/workflows/ci.yml/runs?branch=$Branch&event=push&status=success&per_page=1"
    }
} catch { Fail "Không đọc được trạng thái CI trên GitHub (mạng?). Không cập nhật." }
if (-not $runs.workflow_runs -or $runs.workflow_runs.Count -lt 1) {
    if ($Ref) { Fail "Commit $Ref chưa có lần CI nào XANH. Không cài." }
    Fail "Không tìm thấy commit CI xanh trên $Branch."
}
$sha = [string]$runs.workflow_runs[0].head_sha
if ($sha -notmatch '^[0-9a-f]{40}$') { Fail "GitHub trả SHA lạ." }
$old = Get-EnvValue "CT_REF"
Write-Host "Commit: $sha (CI xanh lúc $($runs.workflow_runs[0].updated_at))"
if ($old -and $old -ne $sha) { Write-Host "Đang chạy: $old  → quay về được bằng: .\cap-nhat.ps1 -Ref $old" }
if ($old -eq $sha) { Write-Host "Đã ở commit này; chỉ kiểm hệ thống đang chạy." }

# --- 4. docker-compose.yml của đúng commit ----------------------------------------------------------
Step "Tải docker-compose.yml của commit"
$tmp = Join-Path $PSScriptRoot "docker-compose.yml.moi"
try {
    Invoke-WebRequest -UseBasicParsing -Headers $Headers -OutFile $tmp `
        -Uri "https://raw.githubusercontent.com/$Repo/$sha/deploy/docker-compose.yml"
} catch { Fail "Không tải được docker-compose.yml của commit $sha." }
$cur = Join-Path $PSScriptRoot "docker-compose.yml"
if ((Test-Path -LiteralPath $cur) -and ((Get-FileHash $cur).Hash -ne (Get-FileHash $tmp).Hash)) {
    Copy-Item -LiteralPath $cur -Destination "$cur.cu" -Force
    Write-Host "docker-compose.yml đổi theo commit mới (bản cũ: docker-compose.yml.cu)."
}
Move-Item -LiteralPath $tmp -Destination $cur -Force
$canh = "docker-compose.canh-app.yml"
$coCanh = $false
try {
    Invoke-WebRequest -UseBasicParsing -Headers $Headers -OutFile (Join-Path $PSScriptRoot "$canh.moi") `
        -Uri "https://raw.githubusercontent.com/$Repo/$sha/$canh"
    Move-Item -LiteralPath (Join-Path $PSScriptRoot "$canh.moi") -Destination (Join-Path $PSScriptRoot $canh) -Force
    $coCanh = $true
} catch { Write-Host "Không tải được phần canh app của commit này (commit cũ chưa có, hoặc lỗi mạng). Bỏ qua." -ForegroundColor Yellow }
try {
    $remoteScript = (Invoke-WebRequest -UseBasicParsing -Headers $Headers `
        -Uri "https://raw.githubusercontent.com/$Repo/$sha/deploy/cap-nhat.ps1").Content
    $norm = { param($t) $t.Replace("`r", "").TrimStart([char]0xFEFF) }
    if ((& $norm $remoteScript) -ne (& $norm ([IO.File]::ReadAllText($PSCommandPath, $Utf8)))) {
        Write-Host "Lưu ý: commit này có cap-nhat.ps1 mới — tải lại từ GitHub cho lần sau." -ForegroundColor Yellow
    }
} catch { }

# Biến cho compose trong tiến trình này (không ghi .env cho tới khi build xong).
$env:CT_REF = $sha
$hash = Get-EnvValue "CT_DASHBOARD_PASSWORD_HASH"
$needPassword = $DoiMatKhau -or -not $hash
if ($needPassword) { $env:CT_DASHBOARD_PASSWORD_HASH = "scrypt:1:1:1:chua:co" }  # chỉ để build

# --- 5. Sao lưu trước khi cập nhật -----------------------------------------------------------------
$ps = Invoke-DockerQuiet ps --filter "name=^ct-backup$" --format "{{.Names}}"
# Docker tắt giữa chừng: "không hỏi được" không phải là "không chạy" (gặp thật tối 24/12: bỏ qua sao lưu).
if ($ps.Code -ne 0) { Fail "Docker ngừng trả lời. Đợi Docker Desktop báo 'running' rồi chạy lại." }
$running = ($ps.Lines -join "").Trim() -eq "ct-backup"
if ($old -and $old -ne $sha -and -not $running -and -not $BoQuaSaoLuu) {
    Fail "ct-backup không chạy nên không sao lưu được — không cập nhật. Chạy 'docker compose up -d' rồi thử lại. (Chấp nhận rủi ro: thêm -BoQuaSaoLuu)"
}
if ($running -and $old -ne $sha) {
    Step "Sao lưu trước khi cập nhật"
    $r = Invoke-DockerQuiet exec ct-backup /usr/local/bin/ct/backup.sh once
    $r.Lines | Where-Object { $_ -notmatch '^pg_dump: ' } | ForEach-Object { Write-Host $_ }
    if ($r.Code -ne 0) {
        if (-not $BoQuaSaoLuu) { Fail "Sao lưu lỗi — không cập nhật. (Chấp nhận rủi ro: thêm -BoQuaSaoLuu)" }
        Write-Host "Sao lưu lỗi — tiếp tục vì có -BoQuaSaoLuu." -ForegroundColor Yellow
    }
}

# --- 6. Build + mật khẩu Dashboard ----------------------------------------------------------------
Step "Build image từ GitHub (lần đầu vài phút)"
Invoke-Docker compose build
if ($needPassword) {
    Step "Đặt mật khẩu Dashboard"
    $a = Read-Host "Mật khẩu Dashboard (ít nhất 12 ký tự)" -AsSecureString
    $b = Read-Host "Nhập lại" -AsSecureString
    $pa = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($a))
    $pb = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($b))
    if ($pa -ne $pb) { Fail "Hai lần nhập không khớp." }
    if ($pa.Length -lt 12) { Fail "Mật khẩu quá ngắn (ít nhất 12 ký tự)." }
    $prevEnc = $OutputEncoding
    $OutputEncoding = $Utf8  # PowerShell 5.1 mặc định gửi ASCII vào stdin → hỏng ký tự có dấu
    $h = ($pa | & docker run --rm -i crypto-trading/backend:latest ct-hash-password --stdin)
    $OutputEncoding = $prevEnc
    $pa = $null; $pb = $null
    if ($LASTEXITCODE -ne 0 -or "$h" -notmatch '^scrypt:[0-9]+:[0-9]+:[0-9]+:[A-Za-z0-9+/]+={0,2}:[A-Za-z0-9+/]+={0,2}$') {
        Fail "Không băm được mật khẩu."
    }
    Set-EnvValue "CT_DASHBOARD_PASSWORD_HASH" "$h"
    Remove-Item Env:\CT_DASHBOARD_PASSWORD_HASH
    Write-Host "Đã lưu chuỗi băm vào .env (mật khẩu không lưu ở đâu)."
}

# --- 7. Chạy ----------------------------------------------------------------------------------------
Step "Chạy hệ thống"
# Thư mục sao lưu PHẢI có trên máy trước khi chạy compose: nếu chưa có, Docker Desktop có thể tạo
# nó TRONG máy ảo của Docker → bản sao lưu nằm chỗ không thấy được (gặp khi thử thật).
$bdir = Get-EnvValue "CT_BACKUP_DIR"
if (-not $bdir) { $bdir = "./backups" }
if (-not [IO.Path]::IsPathRooted($bdir)) { $bdir = Join-Path $PSScriptRoot $bdir }
New-Item -ItemType Directory -Force -Path $bdir | Out-Null
Write-Host "Thư mục sao lưu: $bdir"
Set-EnvValue "CT_REF" $sha
Remove-Item Env:\CT_REF
Invoke-Docker compose up -d
$state = ""
for ($i = 0; $i -lt 60; $i++) {
    $state = ((Invoke-DockerQuiet inspect -f "{{.State.Health.Status}}" ct-backend).Lines -join "").Trim()
    if ($state -eq "healthy") { break }
    Start-Sleep -Seconds 3
}
if ($state -ne "healthy") {
    & docker compose logs --tail 40 backend
    Fail "Backend không healthy sau 3 phút. Quay về bản trước: .\cap-nhat.ps1 -Ref $old"
}
if ($coCanh) {
    $r = Invoke-DockerQuiet compose -f $canh up -d
    if ($r.Code -eq 0) { Write-Host "Phần canh app đang chạy (ct-canh-app)." }
    else {
        $r.Lines | ForEach-Object { Write-Host $_ }
        Write-Host "Phần canh app KHÔNG chạy được. App vẫn chạy, nhưng app dừng thì không có tin báo." -ForegroundColor Yellow
    }
}
$url = Get-EnvValue "CT_PUBLIC_URL"
Write-Host ""
Write-Host "XONG. Mở $url (hoặc http://localhost:8090). Commit đang chạy: $sha" -ForegroundColor Green
Write-Host "Sau khi khởi động, Safety luôn ở PAUSED hoặc HALTED — kiểm tra rồi mới mở lại."

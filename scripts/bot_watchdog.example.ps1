# Пример «смотрителя» бота для Windows: запускать по расписанию (например, каждые 10 минут).
# Замените пути на свои.
$ErrorActionPreference = "SilentlyContinue"
$root = "C:\path\to\archi-org-bot"
$py = "C:\path\to\python.exe"
$found = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*bot.py*' }
if (-not $found) {
  Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "cd /d `"$root`" && `"$py`" -u bot.py >> logs\bot.log 2>&1" -WindowStyle Hidden
}

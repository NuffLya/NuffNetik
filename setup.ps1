Write-Host "Проверка установки Ollama..." -ForegroundColor Cyan

$OLLAMA_API = "http://localhost:11434/api/tags"

try {
    $response = Invoke-RestMethod -Uri $OLLAMA_API -Method Get -ErrorAction Stop
    Write-Host "Ollama работает" -ForegroundColor Green
    
    $hasPhi3 = $response.models | Where-Object { $_.name -like "*phi3*" }
    
    if ($hasPhi3) {
        Write-Host "Модель phi3 установлена" -ForegroundColor Green
        Write-Host "  Версия: $($hasPhi3.name)" -ForegroundColor Gray
    } else {
        Write-Host "Модель phi3 не найдена" -ForegroundColor Yellow
        Write-Host "Запусти вручную: ollama pull phi3" -ForegroundColor Yellow
    }
    
    Write-Host "`nДоступные инструменты:" -ForegroundColor Cyan
    Write-Host "  .\start.ps1 - запуск веб-приложения" -ForegroundColor Gray
    
} catch {
    Write-Host "Ollama не запущен или не установлен" -ForegroundColor Red
    Write-Host "Установи с: https://ollama.com/download/windows" -ForegroundColor Yellow
    Write-Host "После установки запусти Ollama и повтори проверку" -ForegroundColor Yellow
}

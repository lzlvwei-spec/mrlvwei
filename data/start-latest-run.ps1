$body = @{
  novel_id = "novel_f1a5b7d3b5ac47498faa323310743ca9"
  target_length = "auto"
  generate_scripts = $true
  run_mode = "preview_run"
} | ConvertTo-Json -Depth 5
Invoke-RestMethod -Uri "http://127.0.0.1:8000/runs" -Method Post -ContentType "application/json" -Body $body | ConvertTo-Json -Depth 20 | Set-Content -Path "D:\\codex\\drama-agent-factory\\data\\latest-run-response.json" -Encoding utf8

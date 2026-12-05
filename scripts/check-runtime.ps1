$knowledgeRoot = Split-Path $PSScriptRoot -Parent
& (Join-Path $knowledgeRoot '.venv\Scripts\python.exe') --version
Get-PSDrive -PSProvider FileSystem | Select-Object Name,Used,Free

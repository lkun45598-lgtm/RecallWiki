param([ValidateSet('review','mcp')][string]$Mode='review')
$ErrorActionPreference = 'Stop'
$knowledgeRoot = Split-Path $PSScriptRoot -Parent
& (Join-Path $knowledgeRoot '.venv\Scripts\python.exe') -m personal_knowledge $Mode --db (Join-Path $knowledgeRoot 'data\knowledge.sqlite3')
exit $LASTEXITCODE

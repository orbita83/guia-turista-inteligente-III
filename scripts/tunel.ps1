<#
.SYNOPSIS
  Sobe o túnel seguro que expõe o backend ao n8n (spec 003, issue #19 / T0018).

.DESCRIPTION
  Só passam pelo túnel `/healthz` e `/api/v1/suporte/*`. Qualquer outra rota
  (`/metrics`, `/circuits`, `/docs`, `/openapi.json`, `/api/v1/operacao/*`, roteiros...)
  recebe 404 do próprio túnel, antes de chegar ao backend.

  Provedor padrão: Cloudflare Tunnel nomeado (URL estável, não muda a cada reinício).
  Alternativa: ngrok com domínio reservado e Traffic Policy (-Provedor ngrok).

  Pré-requisitos (uma vez):
    Cloudflare: `cloudflared tunnel login` e `cloudflared tunnel create <nome>`,
                depois `cloudflared tunnel route dns <nome> <hostname>`.
    ngrok:      `ngrok config add-authtoken <token>` (o token fica no config do ngrok,
                nunca neste arquivo) e um domínio reservado no painel.

  Nenhum segredo é lido ou gravado por este script. A URL pública resultante é o
  `BACKEND_BASE_URL` do n8n: repasse a P2 (Mailson) por canal privado.

.EXAMPLE
  pwsh scripts/tunel.ps1 -Hostname guia-api.exemplo.com.br -TunnelName guia-turista

.EXAMPLE
  pwsh scripts/tunel.ps1 -Provedor ngrok -Hostname guia-api.ngrok.app
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string] $Hostname,

    [string] $TunnelName = 'guia-turista',

    [ValidateSet('cloudflare', 'ngrok')]
    [string] $Provedor = 'cloudflare',

    [int] $PortaBackend = 8001,

    # Só gera o arquivo de configuração e mostra o comando, sem subir o túnel.
    [switch] $SomenteGerar
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# Fora do repositório: a configuração gerada nunca entra em commit.
$pastaConfig = Join-Path $HOME '.guia-turista-tunel'
New-Item -ItemType Directory -Force -Path $pastaConfig | Out-Null
$origem = "http://localhost:$PortaBackend"

function Write-ArquivoSemBom {
    # cloudflared e ngrok leem YAML; evita o BOM que o Windows PowerShell 5.1 grava com -Encoding utf8.
    param([Parameter(Mandatory = $true)][string] $Caminho, [Parameter(ValueFromPipeline = $true)][string] $Conteudo)
    process { [System.IO.File]::WriteAllText($Caminho, $Conteudo, [System.Text.UTF8Encoding]::new($false)) }
}

function Assert-Comando([string] $nome) {
    if (-not (Get-Command $nome -ErrorAction SilentlyContinue)) {
        throw "Comando '$nome' não encontrado no PATH. Instale-o antes de subir o túnel."
    }
}

if ($Provedor -eq 'cloudflare') {
    $arquivo = Join-Path $pastaConfig 'cloudflared.yml'
    # Regras avaliadas em ordem: as duas permitidas e, por fim, 404 para todo o resto.
    @"
tunnel: $TunnelName
ingress:
  - hostname: $Hostname
    path: ^/healthz$
    service: $origem
  - hostname: $Hostname
    path: ^/api/v1/suporte/.*
    service: $origem
  - service: http_status:404
"@ | Write-ArquivoSemBom -Caminho $arquivo

    Write-Host "Configuração gerada em $arquivo"
    if (-not $SomenteGerar) {
        Assert-Comando 'cloudflared'
        & cloudflared tunnel ingress validate --config $arquivo
        if ($LASTEXITCODE -ne 0) { throw 'Regras de ingress inválidas.' }
        Write-Host "Túnel no ar: https://$Hostname  (Ctrl+C encerra)"
        & cloudflared tunnel --config $arquivo run $TunnelName
    }
    else {
        Write-Host "Para subir: cloudflared tunnel --config `"$arquivo`" run $TunnelName"
    }
}
else {
    $arquivo = Join-Path $pastaConfig 'ngrok-policy.yml'
    @"
on_http_request:
  - expressions:
      - "!(req.url.path == '/healthz' || req.url.path.startsWith('/api/v1/suporte/'))"
    actions:
      - type: custom-response
        config:
          status_code: 404
          body: "Not Found"
"@ | Write-ArquivoSemBom -Caminho $arquivo

    Write-Host "Traffic Policy gerada em $arquivo"
    if (-not $SomenteGerar) {
        Assert-Comando 'ngrok'
        Write-Host "Túnel no ar: https://$Hostname  (Ctrl+C encerra)"
        & ngrok http $PortaBackend --url $Hostname --traffic-policy-file $arquivo
    }
    else {
        Write-Host "Para subir: ngrok http $PortaBackend --url $Hostname --traffic-policy-file `"$arquivo`""
    }
}

Write-Host ''
Write-Host 'Conferência (esperado: 404, 404, 404, 200, 401):'
Write-Host "  curl.exe -i https://$Hostname/metrics"
Write-Host "  curl.exe -i https://$Hostname/circuits"
Write-Host "  curl.exe -i https://$Hostname/docs"
Write-Host "  curl.exe -i https://$Hostname/healthz"
Write-Host "  curl.exe -i https://$Hostname/api/v1/suporte/status"

<#
.SYNOPSIS
  Smoke test integrado da spec 003 (issue #20 / T0019).

.DESCRIPTION
  Executa os 7 passos da issue #20 contra o backend publicado (túnel) e o backend
  local, imprime OK/FALHOU por passo e grava o log em `docs/evidencias/`.

  Passos:
    1. GET /healthz pela URL do túnel -> 200.
    2. /metrics, /circuits, /docs, /openapi.json e /api/v1/operacao/telemetria
       pelo túnel -> bloqueados (qualquer status diferente de 200).
    3. POST /api/v1/suporte/testardlq com X-Support-Key -> 202 {trace_id, scheduled};
       confirmação manual do alerta no Telegram; recorte do log do uvicorn em
       `07-logs-backgroundtasks.log` (com -UvicornLog).
    4. GET /api/v1/suporte/status sem chave -> 401; com chave -> 200 (weather e guide).
    5. Manual: /status e /telemetria no Telegram.
    6. POST /api/v1/despacho/roteiro -> 202; confirmação manual do e-mail.
    7. Falha real (-FalhaPath) -> 500 {detail, trace_id}; confirmação manual da DLQ.

  O túnel só deixa passar /healthz e /api/v1/suporte/*. Por isso os passos 6 e 7
  usam -AppUrl (o backend local, por padrão igual a -BaseUrl).

  Segurança: a chave vem por parâmetro ou por $env:SUPPORT_API_KEY, nunca deste
  arquivo. No log, a chave, a URL do túnel, o e-mail e o cookie são mascarados.

  Sem n8n (N8N_WEBHOOK_BASE_URL vazia no backend), rode com -Local: a saída e a
  evidência 7 recebem o rótulo [LOCAL] e não valem como entrega real.

.EXAMPLE
  pwsh scripts/smoke-003.ps1 -BaseUrl https://<tunel> -SupportKey <chave> -AppUrl http://localhost:8001 -Email <seu-email> -UvicornLog .\uvicorn.log

.EXAMPLE
  powershell -File scripts/smoke-003.ps1 -BaseUrl http://localhost:8001 -SupportKey <chave-de-teste> -Local -SkipManual
#>
[CmdletBinding()]
param(
    # URL pública do túnel (ou http://localhost:8001 com -Local).
    [Parameter(Mandatory = $true)]
    [string] $BaseUrl,

    # Chave de suporte. Se omitida, usa $env:SUPPORT_API_KEY.
    [string] $SupportKey = $env:SUPPORT_API_KEY,

    # Backend direto (sem túnel), usado nos passos 6 e 7. Padrão: -BaseUrl.
    [string] $AppUrl,

    # Passo 6: e-mail que recebe o roteiro. Sem ele, o passo 6 é pulado.
    [string] $Email,

    # Passo 6: trip_id real e o cookie da sessão dona da viagem ("nome=valor",
    # copiado do navegador). Sem os dois, o script cria uma sessão de visitante
    # e envia um roteiro de teste rotulado "[TESTE]".
    [string] $TripId,
    [string] $SessionCookie,

    # Passo 7: rota que provoca uma falha real no ambiente local.
    [string] $FalhaPath,
    [ValidateSet('GET', 'POST', 'PUT', 'PATCH', 'DELETE')]
    [string] $FalhaMetodo = 'POST',
    [string] $FalhaCorpoJson,

    # Log do uvicorn (redirecionado para arquivo) para recortar a evidência 7.
    [string] $UvicornLog,

    # Execução sem n8n real: rotula a saída como [LOCAL].
    [switch] $Local,

    # Não pergunta nada; os passos manuais ficam como PENDENTE.
    [switch] $SkipManual,

    [string] $PastaSaida
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($SupportKey)) {
    throw 'Informe -SupportKey ou defina $env:SUPPORT_API_KEY. A chave nunca fica neste arquivo.'
}
$BaseUrl = $BaseUrl.TrimEnd('/')
if ([string]::IsNullOrWhiteSpace($AppUrl)) { $AppUrl = $BaseUrl }
$AppUrl = $AppUrl.TrimEnd('/')
if ([string]::IsNullOrWhiteSpace($PastaSaida)) {
    $PastaSaida = Join-Path (Split-Path -Parent $PSScriptRoot) 'docs/evidencias'
}
New-Item -ItemType Directory -Force -Path $PastaSaida | Out-Null

$rotulo = if ($Local) { '[LOCAL] ' } else { '' }
$inicio = Get-Date
$arquivoLog = Join-Path $PastaSaida ("smoke-003-{0}.log" -f $inicio.ToString('yyyyMMdd-HHmmss'))
$linhasLog = New-Object System.Collections.Generic.List[string]
$resultados = New-Object System.Collections.Generic.List[object]

function Ocultar([string] $texto) {
    if ($null -eq $texto) { return '' }
    $saida = $texto.Replace($SupportKey, '***')
    if (-not $Local -and $BaseUrl -match '^https?://') {
        $saida = $saida.Replace($BaseUrl, '<BASE_URL>')
        # Mensagens de erro de conexão citam só o host do túnel.
        $hostTunel = ([Uri]$BaseUrl).Host
        if ($hostTunel) { $saida = [regex]::Replace($saida, [regex]::Escape($hostTunel), '<tunel>', 'IgnoreCase') }
    }
    if ($SessionCookie) {
        $saida = $saida.Replace($SessionCookie, '<cookie>')
        $valorCookie = ($SessionCookie.Split('=', 2) | Select-Object -Last 1).Trim()
        if ($valorCookie) { $saida = $saida.Replace($valorCookie, '<cookie>') }
    }
    # IPs (pelo túnel, o uvicorn registra o IP público de quem chamou): mantém só o 1º octeto.
    $saida = [regex]::Replace($saida, '\b(?!127\.)(\d{1,3})\.\d{1,3}\.\d{1,3}\.\d{1,3}\b', '$1.x.x.x')
    # E-mails: mantém a primeira letra e o domínio.
    return [regex]::Replace($saida, '([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})', '$1***@$2')
}

function Escrever([string] $linha, [string] $cor = 'Gray') {
    $limpa = Ocultar $linha
    Write-Host $limpa -ForegroundColor $cor
    $linhasLog.Add($limpa)
}

function Registrar([string] $passo, [string] $estado, [string] $detalhe) {
    $cor = switch -Regex ($estado) {
        '^OK' { 'Green' }
        'FALHOU' { 'Red' }
        default { 'Yellow' }
    }
    $resultados.Add([pscustomobject]@{ Passo = $passo; Estado = $estado; Detalhe = (Ocultar $detalhe) })
    Escrever ("{0}[{1}] {2} - {3}" -f $rotulo, $estado, $passo, $detalhe) $cor
}

function Ler-Cabecalho($cabecalhos, [string] $nome) {
    if ($null -eq $cabecalhos) { return $null }
    foreach ($chave in @($cabecalhos.Keys)) {
        if ([string]::Equals([string]$chave, $nome, [StringComparison]::OrdinalIgnoreCase)) {
            $valor = $cabecalhos[$chave]
            if ($valor -is [array]) { return [string]$valor[0] }
            return [string]$valor
        }
    }
    return $null
}

function Invoke-Http {
    param(
        [string] $Metodo,
        [string] $Url,
        [hashtable] $Cabecalhos = @{},
        [string] $CorpoJson,
        $Sessao
    )
    # O ngrok gratuito responde 200 com uma página HTML de aviso a clientes com cara de navegador
    # (o Invoke-WebRequest se apresenta como "Mozilla/5.0 ... WindowsPowerShell"). Esse cabeçalho
    # pula o aviso; o Cloudflare e o backend o ignoram.
    $todosCabecalhos = @{ 'ngrok-skip-browser-warning' = '1' }
    foreach ($nome in $Cabecalhos.Keys) { $todosCabecalhos[$nome] = $Cabecalhos[$nome] }
    $parametros = @{
        Method          = $Metodo
        Uri             = $Url
        Headers         = $todosCabecalhos
        UseBasicParsing = $true
        TimeoutSec      = 30
    }
    if ($CorpoJson) {
        $parametros.Body = [System.Text.Encoding]::UTF8.GetBytes($CorpoJson)
        $parametros.ContentType = 'application/json; charset=utf-8'
    }
    if ($Sessao) { $parametros.WebSession = $Sessao }

    if ($PSVersionTable.PSVersion.Major -ge 7) {
        $parametros.SkipHttpErrorCheck = $true
        try {
            $r = Invoke-WebRequest @parametros
            return [pscustomobject]@{ Status = [int]$r.StatusCode; Cabecalhos = $r.Headers; Corpo = [string]$r.Content; Erro = $null }
        } catch {
            return [pscustomobject]@{ Status = 0; Cabecalhos = $null; Corpo = ''; Erro = $_.Exception.Message }
        }
    }

    try {
        $r = Invoke-WebRequest @parametros
        return [pscustomobject]@{ Status = [int]$r.StatusCode; Cabecalhos = $r.Headers; Corpo = [string]$r.Content; Erro = $null }
    } catch [System.Net.WebException] {
        $resposta = $_.Exception.Response
        if ($null -eq $resposta) {
            return [pscustomobject]@{ Status = 0; Cabecalhos = $null; Corpo = ''; Erro = $_.Exception.Message }
        }
        # No 5.1 o corpo do erro já foi lido pelo cmdlet e fica em ErrorDetails.
        $corpo = if ($_.ErrorDetails -and $_.ErrorDetails.Message) { [string]$_.ErrorDetails.Message } else { '' }
        $cab = @{}
        foreach ($nome in $resposta.Headers.AllKeys) { $cab[$nome] = $resposta.Headers[$nome] }
        return [pscustomobject]@{ Status = [int]$resposta.StatusCode; Cabecalhos = $cab; Corpo = $corpo; Erro = $null }
    }
}

function Ler-Json([string] $texto) {
    try { return $texto | ConvertFrom-Json } catch { return $null }
}

function Tem-Propriedade($objeto, [string] $nome) {
    return $null -ne $objeto -and @($objeto.PSObject.Properties.Name) -contains $nome
}

function Confirmar([string] $passo, [string] $pergunta) {
    if ($SkipManual) {
        Registrar $passo 'PENDENTE' "confirmação manual: $pergunta"
        return
    }
    # A pergunta aparece no terminal (e em gravações de tela): mascara antes.
    $resposta = Read-Host "$(Ocultar $pergunta) (s/n)"
    if ($resposta -match '^(s|sim|y|yes)$') {
        Registrar $passo 'OK (manual)' $pergunta
    } else {
        Registrar $passo 'FALHOU (manual)' $pergunta
    }
}

function Descrever($r) {
    if ($r.Status -eq 0) { return "sem resposta ($($r.Erro))" }
    return "HTTP $($r.Status)"
}

$chave = @{ 'X-Support-Key' = $SupportKey }

Escrever ("{0}Smoke test spec 003 (#20) - {1:yyyy-MM-dd HH:mm:ss zzz}" -f $rotulo, $inicio) 'Cyan'
Escrever ("BaseUrl={0} AppUrl={1} PowerShell={2}" -f $BaseUrl, $AppUrl, $PSVersionTable.PSVersion) 'Cyan'
if ($Local) {
    Escrever '[LOCAL] Execução sem n8n real: não apresentar como entrega real.' 'Yellow'
}

# 1. /healthz
$r = Invoke-Http GET "$BaseUrl/healthz"
if ($r.Status -eq 200) { Registrar '1. /healthz' 'OK' (Descrever $r) }
else { Registrar '1. /healthz' 'FALHOU' "esperado 200, veio $(Descrever $r)" }

# 2. Rotas internas bloqueadas pelo túnel
foreach ($caminho in @('/metrics', '/circuits', '/docs', '/openapi.json', '/api/v1/operacao/telemetria')) {
    $r = Invoke-Http GET "$BaseUrl$caminho"
    $passo = "2. $caminho bloqueado"
    # Só uma recusa explícita prova o bloqueio. Sem resposta ou 5xx não provam nada.
    if ($r.Status -in @(401, 403, 404)) {
        Registrar $passo 'OK' (Descrever $r)
    } elseif ($r.Status -eq 0) {
        Registrar $passo 'FALHOU' "$(Descrever $r): sem resposta, não dá para afirmar o bloqueio"
    } elseif ($r.Status -eq 200 -and $Local) {
        Registrar $passo 'AVISO' "HTTP 200 sem túnel; o passo 2 só vale pela URL do túnel (ou APP_ENV=production para /docs)"
    } elseif ($r.Status -eq 200) {
        Registrar $passo 'FALHOU' 'HTTP 200: a rota está exposta'
    } else {
        Registrar $passo 'FALHOU' "esperado 401, 403 ou 404, veio $(Descrever $r)"
    }
}

# 3. /testardlq
$traceDlq = $null
$r = Invoke-Http POST "$BaseUrl/api/v1/suporte/testardlq" $chave
$json = Ler-Json $r.Corpo
$requestId = Ler-Cabecalho $r.Cabecalhos 'X-Request-ID'
if ($r.Status -eq 202 -and (Tem-Propriedade $json 'trace_id') -and $json.scheduled -eq $true) {
    $traceDlq = [string]$json.trace_id
    if (-not $requestId) {
        Registrar '3. /testardlq' 'FALHOU' "resposta sem X-Request-ID; não dá para conferir o trace_id ($traceDlq)"
    } elseif ($requestId -ne $traceDlq) {
        Registrar '3. /testardlq' 'FALHOU' "trace_id ($traceDlq) diferente de X-Request-ID ($requestId)"
    } else {
        Registrar '3. /testardlq' 'OK' "HTTP 202 trace_id=$traceDlq"
    }
    Confirmar '3. alerta DLQ no Telegram' "O alerta de teste com trace_id=$traceDlq chegou ao grupo técnico do Telegram?"
} else {
    Registrar '3. /testardlq' 'FALHOU' "esperado 202 {trace_id, scheduled}, veio $(Descrever $r)"
}

if ($UvicornLog -and $traceDlq) {
    if (Test-Path -LiteralPath $UvicornLog) {
        # O envio acontece em BackgroundTasks, depois da resposta: dá tempo ao log.
        Start-Sleep -Seconds 3
        # O log pode vir em UTF-16 (*> do Windows PowerShell), UTF-8 ou na página ANSI (cp1252,
        # quando o Python grava redirecionado): com BOM, o Get-Content detecta; sem BOM, tenta
        # UTF-8 estrito e cai para ANSI, para não gravar "Conclu�do" na evidência.
        # O uvicorn ainda está gravando: abrir com FileShare.ReadWrite (ReadAllBytes falharia).
        $fluxo = New-Object System.IO.FileStream((Resolve-Path -LiteralPath $UvicornLog).ProviderPath, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
        try {
            $memoria = New-Object System.IO.MemoryStream
            $fluxo.CopyTo($memoria)
            $bytes = $memoria.ToArray()
        } finally { $fluxo.Dispose() }
        $temBom = $bytes.Length -ge 2 -and (($bytes[0] -eq 0xFF -and $bytes[1] -eq 0xFE) -or ($bytes[0] -eq 0xFE -and $bytes[1] -eq 0xFF) -or ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF))
        if ($temBom) {
            $todas = @(Get-Content -LiteralPath $UvicornLog)
        } else {
            try { $texto = (New-Object System.Text.UTF8Encoding($false, $true)).GetString($bytes) }
            catch { $texto = [System.Text.Encoding]::Default.GetString($bytes) }
            $todas = @($texto -split "`r?`n")
        }
        $indices = @(for ($i = 0; $i -lt $todas.Count; $i++) {
                if ($todas[$i].Contains($traceDlq)) {
                    # Log quebrado pelo console (*> no PowerShell): inclui o início do registro.
                    if ($i -gt 0 -and $todas[$i] -notmatch '^(\d{4}-\d{2}-\d{2}|INFO|WARNING|ERROR)') { $i - 1 }
                    $i
                }
            })
        $acesso = @(for ($i = 0; $i -lt $todas.Count; $i++) { if ($todas[$i] -match 'POST /api/v1/suporte/testardlq') { $i } })
        if ($acesso.Count -gt 0) { $indices += $acesso[-1] }
        $indices = @($indices | Sort-Object -Unique)
        if ($indices.Count -gt 0) {
            $evidencia = Join-Path $PastaSaida '07-logs-backgroundtasks.log'
            $cabecalho = @(
                "# ${rotulo}Evidência 7 (P1): resposta do /testardlq e envio do evento em BackgroundTasks",
                "# Gerado por scripts/smoke-003.ps1 em $($inicio.ToString('yyyy-MM-dd HH:mm:ss zzz'))",
                "# trace_id=$traceDlq"
            )
            $conteudo = $cabecalho + @($indices | ForEach-Object { Ocultar $todas[$_] })
            [System.IO.File]::WriteAllLines($evidencia, [string[]]$conteudo, (New-Object System.Text.UTF8Encoding($false)))
            Registrar '3. evidência 7' 'OK' "$($indices.Count) linha(s) gravadas em 07-logs-backgroundtasks.log"
        } else {
            Registrar '3. evidência 7' 'FALHOU' "nenhuma linha com o trace_id no log do uvicorn"
        }
    } else {
        Registrar '3. evidência 7' 'FALHOU' "arquivo -UvicornLog não encontrado"
    }
} elseif (-not $UvicornLog) {
    Registrar '3. evidência 7' 'PULADO' 'sem -UvicornLog; recorte o log do uvicorn manualmente'
}

# 4. Suporte sem chave e com chave
$r = Invoke-Http GET "$BaseUrl/api/v1/suporte/status"
if ($r.Status -eq 401) { Registrar '4. /suporte/status sem chave' 'OK' (Descrever $r) }
else { Registrar '4. /suporte/status sem chave' 'FALHOU' "esperado 401, veio $(Descrever $r)" }

$r = Invoke-Http GET "$BaseUrl/api/v1/suporte/status" $chave
$json = Ler-Json $r.Corpo
$nomes = if (Tem-Propriedade $json 'dependencies') { @($json.dependencies | ForEach-Object { $_.name }) } else { @() }
if ($r.Status -eq 200 -and $nomes -contains 'weather' -and $nomes -contains 'guide') {
    Registrar '4. /suporte/status com chave' 'OK' "HTTP 200 status=$($json.status) dependencies=$($nomes -join ',')"
} else {
    Registrar '4. /suporte/status com chave' 'FALHOU' "esperado 200 com weather e guide, veio $(Descrever $r)"
}

# 5. ChatOps no Telegram
Confirmar '5. ChatOps /status' 'Enviou /status no Telegram e o bot respondeu com o estado do backend?'
Confirmar '5. ChatOps /telemetria' 'Enviou /telemetria no Telegram e o bot respondeu com os números?'

# 6. Despacho por e-mail
if (-not $Email) {
    Registrar '6. despacho' 'PULADO' 'sem -Email'
} else {
    $sessao = New-Object Microsoft.PowerShell.Commands.WebRequestSession
    $corpo = $null
    $podeDespachar = $true
    if ($TripId -and $SessionCookie) {
        $partes = $SessionCookie.Split('=', 2)
        if ($partes.Count -ne 2) { throw '-SessionCookie deve ter o formato nome=valor.' }
        $uri = [Uri]$AppUrl
        $sessao.Cookies.Add((New-Object System.Net.Cookie($partes[0].Trim(), $partes[1].Trim(), '/', $uri.Host)))
        $corpo = @{ channel = 'email'; recipient = @{ name = 'Smoke 003'; email = $Email }; trip_id = $TripId }
        $origem = 'trip_id real'
    } else {
        $login = Invoke-Http POST "$AppUrl/api/v1/auth/visitor" @{} $null $sessao
        if ($login.Status -ne 200) {
            # Sem sessão o despacho daria só um 401 repetido: não tenta.
            Registrar '6. sessão de visitante' 'FALHOU' "esperado 200, veio $(Descrever $login); despacho não tentado"
            $podeDespachar = $false
        }
        $corpo = @{
            channel   = 'email'
            recipient = @{ name = 'Smoke 003'; email = $Email }
            itinerary = @{
                trip_id     = 'smoke-003-teste'
                title       = '[TESTE] Smoke test da spec 003'
                origin      = 'Teresina'
                destination = 'Piripiri'
                summary     = 'Roteiro de teste gerado por scripts/smoke-003.ps1; não é uma viagem real.'
                days        = @(@{ day = 1; activities = @(@{ title = '[TESTE] Conferir a chegada deste e-mail' }) })
            }
        }
        $origem = 'roteiro de teste [TESTE] (sem -TripId/-SessionCookie)'
    }
    if ($podeDespachar) {
        $r = Invoke-Http POST "$AppUrl/api/v1/despacho/roteiro" @{ 'Accept-Language' = 'pt-BR' } ($corpo | ConvertTo-Json -Depth 10 -Compress) $sessao
        $json = Ler-Json $r.Corpo
    }
    if (-not $podeDespachar) {
        # Falha já registrada na sessão de visitante.
    } elseif ($r.Status -eq 202 -and (Tem-Propriedade $json 'trace_id')) {
        Registrar '6. despacho' 'OK' "HTTP 202 trace_id=$($json.trace_id) ($origem)"
        Confirmar '6. e-mail recebido' "O e-mail do roteiro chegou à caixa de ${Email}?"
    } else {
        Registrar '6. despacho' 'FALHOU' "esperado 202, veio $(Descrever $r) ($origem)"
    }
}

# 7. Falha real -> 500 {detail, trace_id}
if (-not $FalhaPath) {
    Registrar '7. falha real' 'PULADO' 'informe -FalhaPath com uma rota que falhe de verdade no ambiente local'
} else {
    $r = Invoke-Http $FalhaMetodo "$AppUrl$FalhaPath" @{} $FalhaCorpoJson
    $json = Ler-Json $r.Corpo
    $chaves = if ($json) { @($json.PSObject.Properties.Name | Sort-Object) } else { @() }
    $requestId = Ler-Cabecalho $r.Cabecalhos 'X-Request-ID'
    $vazaTecnico = $r.Corpo -match 'Traceback|stack|Exception|Error\b'
    if ($r.Status -eq 500 -and ($chaves -join ',') -eq 'detail,trace_id' -and -not $vazaTecnico -and
        $requestId -and $requestId -eq [string]$json.trace_id) {
        Registrar '7. falha real' 'OK' "HTTP 500 {detail, trace_id} trace_id=$($json.trace_id)"
        Confirmar '7. alerta DLQ da falha real' "O alerta da DLQ com trace_id=$($json.trace_id) chegou ao Telegram?"
    } else {
        Registrar '7. falha real' 'FALHOU' "esperado 500 só com {detail, trace_id}, veio $(Descrever $r) chaves=$($chaves -join ',')"
    }
}

# Resumo
$falhas = @($resultados | Where-Object { $_.Estado -like 'FALHOU*' })
$pendentes = @($resultados | Where-Object { $_.Estado -in @('PENDENTE', 'PULADO', 'AVISO') })
Escrever ''
Escrever ("{0}Resumo: {1} verificação(ões), {2} falha(s), {3} pendente(s)/pulada(s)/aviso(s)" -f $rotulo, $resultados.Count, $falhas.Count, $pendentes.Count) 'Cyan'
[System.IO.File]::WriteAllLines($arquivoLog, $linhasLog.ToArray(), (New-Object System.Text.UTF8Encoding($false)))
Write-Host "Log: $arquivoLog" -ForegroundColor Cyan

if ($falhas.Count -gt 0) { exit 1 }
exit 0
